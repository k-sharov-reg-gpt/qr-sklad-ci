"""Transactional warehouse domain commands for QR-Sklad.

All commands run through execute_idempotent. They only mutate QR-Sklad physical
stock and operational records; they do not create official MySklad documents.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Sequence

import psycopg

from .runtime import ConnectionFactory, IdempotentResult, execute_idempotent


class CommandValidationError(ValueError):
    """A domain command violates the warehouse input contract."""


def _uuid(value: Any, field: str) -> uuid.UUID:
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise CommandValidationError(f"{field} must be a UUID") from exc


def _quantity(value: Any) -> Decimal:
    if isinstance(value, float) or isinstance(value, bool):
        raise CommandValidationError("quantity must be a decimal string or Decimal, not float")
    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise CommandValidationError("quantity must be a valid decimal") from exc
    if not quantity.is_finite() or quantity <= 0 or quantity > Decimal("99999999999999.999999"):
        raise CommandValidationError("quantity must be positive, finite and within numeric(20,6)")
    if quantity != quantity.quantize(Decimal("0.000001")):
        raise CommandValidationError("quantity supports at most 6 decimal places")
    return quantity


def _require_active_actor(conn: psycopg.Connection[Any], actor: uuid.UUID) -> None:
    row = conn.execute("SELECT is_active FROM qr_sklad.app_users WHERE id=%s FOR SHARE", (actor,)).fetchone()
    if row is None or not row[0]:
        raise CommandValidationError("actor does not exist or is inactive")


def _audit(conn: psycopg.Connection[Any], *, actor: uuid.UUID, action: str,
           entity_type: str, entity_id: uuid.UUID, event_id: uuid.UUID,
           details: Mapping[str, Any]) -> None:
    conn.execute(
        """INSERT INTO qr_sklad.audit_log
             (actor_user_id,action,entity_type,entity_id,event_id,details)
           VALUES (%s,%s,%s,%s,%s,%s::jsonb)""",
        (actor, action, entity_type, entity_id, event_id, json.dumps(details)),
    )


def receive_stock_operation(
    conn: psycopg.Connection[Any], *, payload: Mapping[str, Any], actor_user_id: uuid.UUID
) -> tuple[Mapping[str, Any], uuid.UUID]:
    """Record physical receipt into a receiving/bin location in one transaction."""
    _require_active_actor(conn, actor_user_id)
    product_id = _uuid(payload.get("product_id"), "product_id")
    location_id = _uuid(payload.get("location_id"), "location_id")
    lot_value = payload.get("lot_id")
    lot_id = _uuid(lot_value, "lot_id") if lot_value is not None else None
    quantity = _quantity(payload.get("quantity"))
    quality = payload.get("quality_status", "good")
    section = payload.get("section_code", "")
    if not isinstance(quality, str) or quality not in {"good", "inspection", "quarantine", "defective", "incomplete"}:
        raise CommandValidationError("unsupported quality_status")
    if not isinstance(section, str) or section != section.strip():
        raise CommandValidationError("section_code must be a trimmed string")
    product = conn.execute(
        "SELECT quantity_precision,is_active,requires_lot FROM qr_sklad.products WHERE id=%s FOR SHARE",
        (product_id,),
    ).fetchone()
    if product is None or not product[1]:
        raise CommandValidationError("product does not exist or is inactive")
    precision = int(product[0])
    if quantity != quantity.quantize(Decimal(1).scaleb(-precision)):
        raise CommandValidationError(f"product quantity precision is {precision}")
    location = conn.execute(
        "SELECT location_type,is_active FROM qr_sklad.locations WHERE id=%s FOR SHARE",
        (location_id,),
    ).fetchone()
    if location is None or not location[1] or location[0] == "transit":
        raise CommandValidationError("location does not exist, is inactive or is transit")
    if quality == "good" and location[0] in {"quarantine", "defect"}:
        raise CommandValidationError("good stock cannot be received into quarantine/defect")
    if lot_id is not None:
        lot = conn.execute(
            "SELECT 1 FROM qr_sklad.lots WHERE id=%s AND product_id=%s",
            (lot_id, product_id),
        ).fetchone()
        if lot is None:
            raise CommandValidationError("lot does not belong to product")
    elif product[2]:
        raise CommandValidationError("product requires lot_id")

    event_id = uuid.uuid4()
    balance = conn.execute(
        """INSERT INTO qr_sklad.stock_balances
             (product_id,location_id,lot_id,quality_status,section_code,quantity)
           VALUES (%s,%s,%s,%s,%s,%s)
           ON CONFLICT (product_id,location_id,lot_id,quality_status,section_code)
           DO UPDATE SET quantity=qr_sklad.stock_balances.quantity+EXCLUDED.quantity,
                         updated_at=now()
           RETURNING id,quantity""",
        (product_id, location_id, lot_id, quality, section, quantity),
    ).fetchone()
    # Derive the pre-update balance from the atomic UPSERT result. A SELECT
    # before INSERT cannot see a not-yet-created row and would mis-audit a
    # concurrent first receipt into the same stock key.
    before_quantity = balance[1] - quantity
    conn.execute(
        """INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
           VALUES (%s,'receipt',%s,%s::jsonb)""",
        (event_id, actor_user_id, json.dumps({
            "product_id": str(product_id), "location_id": str(location_id),
            "lot_id": str(lot_id) if lot_id else None, "quantity": format(quantity, "f"),
            "quality_status": quality, "section_code": section, "balance_id": str(balance[0]),
        })),
    )
    conn.execute(
        """INSERT INTO qr_sklad.stock_movements
             (event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
           VALUES (%s,1,%s,NULL,%s,%s)""",
        (event_id, product_id, balance[0], quantity),
    )
    _audit(conn, actor=actor_user_id, action="stock.received", entity_type="stock_balance",
           entity_id=balance[0], event_id=event_id, details={
               "quantity_delta": format(quantity, "f"),
               "quantity_before": format(before_quantity, "f"),
               "quantity_after": format(balance[1], "f"),
           })
    return ({
        "accepted": True, "event_id": str(event_id), "balance_id": str(balance[0]),
        "quantity_before": format(before_quantity, "f"),
        "quantity_after": format(balance[1], "f"),
    }, event_id)


def receive_stock(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    payload: Mapping[str, Any], actor_user_id: uuid.UUID,
) -> IdempotentResult:
    """Idempotent physical receipt command; scope must come from trusted auth context."""
    actor = _uuid(actor_user_id, "actor_user_id")
    command_payload = dict(payload)
    operation = lambda conn: receive_stock_operation(
        conn, payload=command_payload, actor_user_id=actor
    )
    return execute_idempotent(
        connect, scope=scope, idempotency_key=idempotency_key,
        command_type="stock.receive.v1", payload=command_payload, operation=operation,
    )


def dispatch_transfer_operation(
    conn: psycopg.Connection[Any], *, transfer_id: uuid.UUID, actor_user_id: uuid.UUID
) -> tuple[Mapping[str, Any], uuid.UUID]:
    """Atomically dispatch every planned line of an existing draft transfer."""
    _require_active_actor(conn, actor_user_id)
    planned = conn.execute(
        """SELECT tl.planned_quantity,p.quantity_precision,p.is_active
           FROM qr_sklad.transfer_lines tl
           JOIN qr_sklad.products p ON p.id=tl.product_id
           WHERE tl.transfer_id=%s ORDER BY tl.line_no""",
        (transfer_id,),
    ).fetchall()
    if not planned:
        raise CommandValidationError("transfer has no lines")
    for quantity, precision, is_active in planned:
        if not is_active:
            raise CommandValidationError("transfer contains an inactive product")
        if quantity <= 0 or quantity != quantity.quantize(Decimal(1).scaleb(-int(precision))):
            raise CommandValidationError(f"transfer quantity must respect product precision {precision}")
    event_id = conn.execute(
        "SELECT qr_sklad.dispatch_transfer(%s,%s)", (transfer_id, actor_user_id)
    ).fetchone()[0]
    transfer = conn.execute(
        "SELECT status,source_location_id,destination_location_id FROM qr_sklad.transfers WHERE id=%s",
        (transfer_id,),
    ).fetchone()
    _audit(conn, actor=actor_user_id, action="transfer.dispatched", entity_type="transfer",
           entity_id=transfer_id, event_id=event_id, details={
               "status": transfer[0], "source_location_id": str(transfer[1]),
               "destination_location_id": str(transfer[2]),
           })
    return ({"accepted": True, "transfer_id": str(transfer_id),
             "status": transfer[0], "event_id": str(event_id)}, event_id)


def dispatch_transfer(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    transfer_id: uuid.UUID, actor_user_id: uuid.UUID,
) -> IdempotentResult:
    """Idempotently dispatch a previously prepared draft transfer."""
    transfer = _uuid(transfer_id, "transfer_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    payload = {"transfer_id": str(transfer)}
    return execute_idempotent(
        connect, scope=scope, idempotency_key=idempotency_key,
        command_type="transfer.dispatch.v1", payload=payload,
        operation=lambda conn: dispatch_transfer_operation(
            conn, transfer_id=transfer, actor_user_id=actor),
    )


def cancel_draft_transfer(connect: ConnectionFactory, *, scope: str, idempotency_key: str,
                         transfer_id: uuid.UUID, reason: str, actor_user_id: uuid.UUID) -> IdempotentResult:
    transfer, actor = _uuid(transfer_id, "transfer_id"), _uuid(actor_user_id, "actor_user_id")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        raise CommandValidationError("reason is required and must be at most 1000 characters")
    payload = {"transfer_id": str(transfer), "reason": reason.strip()}
    def operation(conn):
        _require_active_actor(conn, actor)
        conn.execute("SELECT qr_sklad.cancel_draft_transfer(%s,%s,%s)", (transfer, actor, reason.strip()))
        return ({"accepted": True, "transfer_id": str(transfer), "status": "cancelled"}, None)
    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
        command_type="transfer.cancel_draft.v1", payload=payload, operation=operation)


def reverse_transfer_line(connect: ConnectionFactory, *, scope: str, idempotency_key: str,
                          transfer_id: uuid.UUID, line_id: uuid.UUID, quantity: Any,
                          reason: str, actor_user_id: uuid.UUID) -> IdempotentResult:
    transfer, line, actor = _uuid(transfer_id, "transfer_id"), _uuid(line_id, "line_id"), _uuid(actor_user_id, "actor_user_id")
    qty = _quantity(quantity)
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        raise CommandValidationError("reason is required and must be at most 1000 characters")
    payload = {"transfer_id": str(transfer), "line_id": str(line), "quantity": format(qty, "f"), "reason": reason.strip()}
    def operation(conn):
        _require_active_actor(conn, actor)
        precision = conn.execute("""SELECT p.quantity_precision FROM qr_sklad.transfer_lines tl
            JOIN qr_sklad.products p ON p.id=tl.product_id WHERE tl.id=%s AND tl.transfer_id=%s AND p.is_active""",
            (line, transfer)).fetchone()
        if precision is None: raise CommandValidationError("transfer line does not exist or product is inactive")
        if qty != qty.quantize(Decimal(1).scaleb(-int(precision[0]))):
            raise CommandValidationError(f"product quantity precision is {precision[0]}")
        event_id = conn.execute("SELECT qr_sklad.reverse_transfer_line(%s,%s,%s,%s,%s)",
            (transfer, line, qty, actor, reason.strip())).fetchone()[0]
        return ({"accepted": True, "transfer_id": str(transfer), "line_id": str(line),
                 "quantity": format(qty, "f"), "status": "physically_reversed", "event_id": str(event_id)}, event_id)
    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
        command_type="transfer.reverse_line.v1", payload=payload, operation=operation)


def receive_transfer_operation(
    conn: psycopg.Connection[Any], *, transfer_id: uuid.UUID,
    receipts: Sequence[Mapping[str, Any]], actor_user_id: uuid.UUID,
) -> tuple[Mapping[str, Any], uuid.UUID]:
    """Accept one or more transfer lines, allowing partial physical receipt."""
    _require_active_actor(conn, actor_user_id)
    if not isinstance(receipts, Sequence) or isinstance(receipts, (str, bytes)) or not receipts:
        raise CommandValidationError("receipts must be a non-empty sequence")
    normalized: list[dict[str, str]] = []
    seen: set[uuid.UUID] = set()
    for index, item in enumerate(receipts):
        if not isinstance(item, Mapping):
            raise CommandValidationError(f"receipts[{index}] must be an object")
        line_id = _uuid(item.get("line_id"), f"receipts[{index}].line_id")
        if line_id in seen:
            raise CommandValidationError("duplicate transfer line in receipts")
        seen.add(line_id)
        quantity = _quantity(item.get("quantity"))
        line = conn.execute(
            """SELECT p.quantity_precision,p.is_active
               FROM qr_sklad.transfer_lines tl
               JOIN qr_sklad.products p ON p.id=tl.product_id
               WHERE tl.id=%s AND tl.transfer_id=%s""",
            (line_id, transfer_id),
        ).fetchone()
        if line is None or not line[1]:
            raise CommandValidationError("receipt line does not exist or product is inactive")
        if quantity != quantity.quantize(Decimal(1).scaleb(-int(line[0]))):
            raise CommandValidationError(f"product quantity precision is {line[0]}")
        normalized.append({"line_id": str(line_id), "quantity": format(quantity, "f")})
    event_id = conn.execute(
        "SELECT qr_sklad.receive_transfer_lines(%s,%s::jsonb,%s)",
        (transfer_id, json.dumps(normalized), actor_user_id),
    ).fetchone()[0]
    status = conn.execute(
        "SELECT status FROM qr_sklad.transfers WHERE id=%s", (transfer_id,)
    ).fetchone()[0]
    _audit(conn, actor=actor_user_id, action="transfer.received", entity_type="transfer",
           entity_id=transfer_id, event_id=event_id, details={
               "status": status, "receipts": normalized,
           })
    return ({"accepted": True, "transfer_id": str(transfer_id),
             "status": status, "event_id": str(event_id), "receipts": normalized}, event_id)


def receive_transfer(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    transfer_id: uuid.UUID, receipts: Sequence[Mapping[str, Any]],
    actor_user_id: uuid.UUID,
) -> IdempotentResult:
    """Idempotently record a full or partial physical transfer receipt."""
    transfer = _uuid(transfer_id, "transfer_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    if not isinstance(receipts, Sequence) or isinstance(receipts, (str, bytes)):
        raise CommandValidationError("receipts must be a sequence")
    payload = {"transfer_id": str(transfer), "receipts": [dict(row) for row in receipts]}
    return execute_idempotent(
        connect, scope=scope, idempotency_key=idempotency_key,
        command_type="transfer.receive.v1", payload=payload,
        operation=lambda conn: receive_transfer_operation(
            conn, transfer_id=transfer, receipts=receipts, actor_user_id=actor),
    )


def reserve_stock_operation(
    conn: psycopg.Connection[Any], *, stock_balance_id: uuid.UUID,
    quantity: Decimal, actor_user_id: uuid.UUID, purpose_type: str,
    purpose_ref: str | None = None,
) -> tuple[Mapping[str, Any], uuid.UUID]:
    """Create a reservation and reserve stock atomically against a locked balance."""
    _require_active_actor(conn, actor_user_id)
    if not isinstance(purpose_type, str) or purpose_type not in {"sale", "order", "project", "machine", "production", "other"}:
        raise CommandValidationError("unsupported reservation purpose_type")
    if purpose_ref is not None and (not isinstance(purpose_ref, str) or purpose_ref != purpose_ref.strip()):
        raise CommandValidationError("purpose_ref must be a trimmed string or null")
    balance = conn.execute(
        """SELECT b.product_id,b.quantity,b.reserved_quantity,b.quality_status,
                  l.location_type,p.is_active,p.quantity_precision
           FROM qr_sklad.stock_balances b
           JOIN qr_sklad.locations l ON l.id=b.location_id
           JOIN qr_sklad.products p ON p.id=b.product_id
           WHERE b.id=%s FOR UPDATE OF b""",
        (stock_balance_id,),
    ).fetchone()
    if balance is None or not balance[5]:
        raise CommandValidationError("stock balance/product does not exist or product is inactive")
    if balance[3] != "good" or balance[4] == "transit":
        raise CommandValidationError("only good stock outside transit can be reserved")
    if quantity != quantity.quantize(Decimal(1).scaleb(-int(balance[6]))):
        raise CommandValidationError(f"product quantity precision is {balance[6]}")
    held = conn.execute(
        """SELECT coalesce(sum(quantity),0) FROM qr_sklad.stock_holds
           WHERE stock_balance_id=%s AND status IN ('active','rejected')""",
        (stock_balance_id,),
    ).fetchone()[0]
    if balance[1] - balance[2] - held < quantity:
        raise CommandValidationError("insufficient available stock after disputed holds")
    conn.execute("SELECT qr_sklad.try_reserve_stock(%s,%s)", (stock_balance_id, quantity))
    event_id = uuid.uuid4()
    reservation_id = uuid.uuid4()
    line_id = uuid.uuid4()
    conn.execute(
        """INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
           VALUES (%s,'reservation_created',%s,%s::jsonb)""",
        (event_id, actor_user_id, json.dumps({
            "reservation_id": str(reservation_id), "stock_balance_id": str(stock_balance_id),
            "quantity": format(quantity, "f"), "purpose_type": purpose_type,
        })),
    )
    conn.execute(
        """INSERT INTO qr_sklad.reservations
             (id,status,purpose_type,purpose_ref,created_by,created_event_id)
           VALUES (%s,'active',%s,%s,%s,%s)""",
        (reservation_id, purpose_type, purpose_ref, actor_user_id, event_id),
    )
    conn.execute(
        """INSERT INTO qr_sklad.reservation_lines
             (id,reservation_id,line_no,product_id,stock_balance_id,quantity,remaining_quantity)
           VALUES (%s,%s,1,%s,%s,%s,%s)""",
        (line_id, reservation_id, balance[0], stock_balance_id, quantity, quantity),
    )
    _audit(conn, actor=actor_user_id, action="stock.reserved", entity_type="reservation",
           entity_id=reservation_id, event_id=event_id, details={
               "stock_balance_id": str(stock_balance_id), "quantity": format(quantity, "f"),
               "purpose_type": purpose_type, "purpose_ref": purpose_ref,
           })
    return ({"accepted": True, "reservation_id": str(reservation_id),
             "reservation_line_id": str(line_id), "event_id": str(event_id),
             "quantity": format(quantity, "f")}, event_id)


def reserve_stock(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    stock_balance_id: uuid.UUID, quantity: Any, actor_user_id: uuid.UUID,
    purpose_type: str, purpose_ref: str | None = None,
) -> IdempotentResult:
    """Idempotently create a reservation for available stock."""
    balance_id = _uuid(stock_balance_id, "stock_balance_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    qty = _quantity(quantity)
    payload = {"stock_balance_id": str(balance_id), "quantity": format(qty, "f"),
               "purpose_type": purpose_type, "purpose_ref": purpose_ref}
    return execute_idempotent(
        connect, scope=scope, idempotency_key=idempotency_key,
        command_type="stock.reserve.v1", payload=payload,
        operation=lambda conn: reserve_stock_operation(
            conn, stock_balance_id=balance_id, quantity=qty, actor_user_id=actor,
            purpose_type=purpose_type, purpose_ref=purpose_ref),
    )


def _reservation_line_action_operation(
    conn: psycopg.Connection[Any], *, reservation_id: uuid.UUID, line_id: uuid.UUID,
    quantity: Decimal, actor_user_id: uuid.UUID, action: str,
) -> tuple[Mapping[str, Any], uuid.UUID]:
    if action not in {"release", "fulfil"}:
        raise CommandValidationError("unsupported reservation action")
    _require_active_actor(conn, actor_user_id)
    line = conn.execute(
        """SELECT rl.product_id,p.quantity_precision
           FROM qr_sklad.reservation_lines rl
           JOIN qr_sklad.products p ON p.id=rl.product_id
           WHERE rl.id=%s AND rl.reservation_id=%s AND p.is_active""",
        (line_id, reservation_id),
    ).fetchone()
    if line is None:
        raise CommandValidationError("reservation line does not exist or product is inactive")
    if quantity != quantity.quantize(Decimal(1).scaleb(-int(line[1]))):
        raise CommandValidationError(f"product quantity precision is {line[1]}")
    event_id = conn.execute(
        "SELECT qr_sklad.apply_reservation_line(%s,%s,%s,%s,%s)",
        (reservation_id, line_id, quantity, actor_user_id, action),
    ).fetchone()[0]
    _audit(conn, actor=actor_user_id, action=f"reservation.{action}d",
           entity_type="reservation", entity_id=reservation_id, event_id=event_id,
           details={"line_id": str(line_id), "quantity": format(quantity, "f")})
    status = conn.execute(
        "SELECT status FROM qr_sklad.reservations WHERE id=%s", (reservation_id,)
    ).fetchone()[0]
    return ({"accepted": True, "reservation_id": str(reservation_id),
             "line_id": str(line_id), "quantity": format(quantity, "f"),
             "action": action, "status": status, "event_id": str(event_id)}, event_id)


def _reservation_line_action(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    reservation_id: uuid.UUID, line_id: uuid.UUID, quantity: Any,
    actor_user_id: uuid.UUID, action: str,
) -> IdempotentResult:
    reservation = _uuid(reservation_id, "reservation_id")
    line = _uuid(line_id, "line_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    qty = _quantity(quantity)
    payload = {"reservation_id": str(reservation), "line_id": str(line),
               "quantity": format(qty, "f")}
    return execute_idempotent(
        connect, scope=scope, idempotency_key=idempotency_key,
        command_type=f"reservation.{action}.v1", payload=payload,
        operation=lambda conn: _reservation_line_action_operation(
            conn, reservation_id=reservation, line_id=line, quantity=qty,
            actor_user_id=actor, action=action),
    )


def release_reservation(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    reservation_id: uuid.UUID, line_id: uuid.UUID, quantity: Any,
    actor_user_id: uuid.UUID,
) -> IdempotentResult:
    """Idempotently release part or all of a reservation line."""
    return _reservation_line_action(
        connect, scope=scope, idempotency_key=idempotency_key,
        reservation_id=reservation_id, line_id=line_id, quantity=quantity,
        actor_user_id=actor_user_id, action="release",
    )


def fulfil_reservation(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    reservation_id: uuid.UUID, line_id: uuid.UUID, quantity: Any,
    actor_user_id: uuid.UUID,
) -> IdempotentResult:
    """Idempotently fulfil part or all of a reservation line from stock."""
    return _reservation_line_action(
        connect, scope=scope, idempotency_key=idempotency_key,
        reservation_id=reservation_id, line_id=line_id, quantity=quantity,
        actor_user_id=actor_user_id, action="fulfil",
    )


def create_draft_transfer(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    source_location_id: uuid.UUID, destination_location_id: uuid.UUID,
    transit_location_id: uuid.UUID, lines: Sequence[Mapping[str, Any]],
    actor_user_id: uuid.UUID,
) -> IdempotentResult:
    """Create a draft transfer and its lines atomically; dispatch is a separate command."""
    actor = _uuid(actor_user_id, "actor_user_id")
    source = _uuid(source_location_id, "source_location_id")
    destination = _uuid(destination_location_id, "destination_location_id")
    transit = _uuid(transit_location_id, "transit_location_id")
    if not isinstance(lines, Sequence) or isinstance(lines, (str, bytes)) or not lines:
        raise CommandValidationError("lines must be a non-empty sequence")
    normalized: list[dict[str, str]] = []
    seen: set[uuid.UUID] = set()
    for index, item in enumerate(lines):
        if not isinstance(item, Mapping):
            raise CommandValidationError(f"lines[{index}] must be an object")
        product = _uuid(item.get("product_id"), f"lines[{index}].product_id")
        balance = _uuid(item.get("source_balance_id"), f"lines[{index}].source_balance_id")
        if balance in seen:
            raise CommandValidationError("duplicate source_balance_id in transfer lines")
        seen.add(balance)
        qty = _quantity(item.get("quantity"))
        normalized.append({"product_id": str(product), "source_balance_id": str(balance),
                           "quantity": format(qty, "f")})
    payload = {"source_location_id": str(source), "destination_location_id": str(destination),
               "transit_location_id": str(transit), "lines": normalized}

    def operation(conn: psycopg.Connection[Any]) -> tuple[Mapping[str, Any], uuid.UUID]:
        _require_active_actor(conn, actor)
        transfer_id = conn.execute(
            "SELECT qr_sklad.create_draft_transfer(%s,%s,%s,%s::jsonb,%s)",
            (source, destination, transit, json.dumps(normalized), actor),
        ).fetchone()[0]
        event_id = conn.execute(
            "SELECT created_event_id FROM qr_sklad.transfers WHERE id=%s", (transfer_id,)
        ).fetchone()[0]
        _audit(conn, actor=actor, action="transfer.draft_created", entity_type="transfer",
               entity_id=transfer_id, event_id=event_id,
               details={"line_count": len(normalized), "source_location_id": str(source),
                        "destination_location_id": str(destination)})
        return ({"accepted": True, "transfer_id": str(transfer_id),
                 "status": "draft", "event_id": str(event_id)}, event_id)

    return execute_idempotent(
        connect, scope=scope, idempotency_key=idempotency_key,
        command_type="transfer.create_draft.v1", payload=payload, operation=operation,
    )


def create_custody(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    recipient_type: str, recipient_ref: str, purpose_type: str,
    purpose_ref: str | None, expected_return_at: Any,
    lines: Sequence[Mapping[str, Any]], actor_user_id: uuid.UUID,
) -> IdempotentResult:
    """Hand stock to a named custodian; source balances and ledger update atomically."""
    actor = _uuid(actor_user_id, "actor_user_id")
    if not isinstance(lines, Sequence) or isinstance(lines, (str, bytes)) or not lines:
        raise CommandValidationError("lines must be a non-empty sequence")
    normalized = []
    seen = set()
    for index, item in enumerate(lines):
        if not isinstance(item, Mapping):
            raise CommandValidationError(f"lines[{index}] must be an object")
        product = _uuid(item.get("product_id"), f"lines[{index}].product_id")
        balance = _uuid(item.get("source_balance_id"), f"lines[{index}].source_balance_id")
        if balance in seen:
            raise CommandValidationError("duplicate source_balance_id in custody lines")
        seen.add(balance)
        normalized.append({"product_id": str(product), "source_balance_id": str(balance),
                           "quantity": format(_quantity(item.get("quantity")), "f")})
    payload = {"recipient_type": recipient_type, "recipient_ref": recipient_ref,
               "purpose_type": purpose_type, "purpose_ref": purpose_ref,
               "expected_return_at": expected_return_at, "lines": normalized}

    def operation(conn):
        _require_active_actor(conn, actor)
        custody_id = conn.execute(
            "SELECT qr_sklad.create_custody(%s,%s,%s,%s,%s,%s::jsonb,%s)",
            (recipient_type, recipient_ref, purpose_type, purpose_ref, expected_return_at,
             json.dumps(normalized), actor),
        ).fetchone()[0]
        event_id = conn.execute(
            "SELECT handed_over_event_id FROM qr_sklad.custody_records WHERE id=%s",
            (custody_id,),
        ).fetchone()[0]
        return ({"accepted": True, "custody_id": str(custody_id),
                 "event_id": str(event_id), "status": "active"}, event_id)

    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
                               command_type="custody.create.v1", payload=payload, operation=operation)


def issue_to_workshop(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    workshop_ref: str, purpose_ref: str | None,
    expected_return_at: Any, lines: Sequence[Mapping[str, Any]],
    actor_user_id: uuid.UUID,
) -> IdempotentResult:
    """Issue stock to a workshop using the custody ledger (no MySklad document)."""
    return create_custody(
        connect, scope=scope, idempotency_key=idempotency_key,
        recipient_type="contractor", recipient_ref=workshop_ref,
        purpose_type="repair", purpose_ref=purpose_ref,
        expected_return_at=expected_return_at, lines=lines, actor_user_id=actor_user_id,
    )


def return_custody_line(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    custody_id: uuid.UUID, line_id: uuid.UUID, quantity: Any,
    condition: str, actor_user_id: uuid.UUID,
) -> IdempotentResult:
    custody = _uuid(custody_id, "custody_id")
    line = _uuid(line_id, "line_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    qty = _quantity(quantity)
    if condition not in {"good", "damaged", "lost"}:
        raise CommandValidationError("condition must be good, damaged or lost")
    payload = {"custody_id": str(custody), "line_id": str(line),
               "quantity": format(qty, "f"), "condition": condition}

    def operation(conn):
        _require_active_actor(conn, actor)
        product = conn.execute(
            """SELECT p.quantity_precision FROM qr_sklad.custody_lines cl
               JOIN qr_sklad.products p ON p.id=cl.product_id
               WHERE cl.id=%s AND cl.custody_id=%s AND p.is_active""",
            (line, custody),
        ).fetchone()
        if product is None:
            raise CommandValidationError("custody line does not exist or product is inactive")
        if qty != qty.quantize(Decimal(1).scaleb(-int(product[0]))):
            raise CommandValidationError(f"product quantity precision is {product[0]}")
        event_id = conn.execute(
            "SELECT qr_sklad.return_custody_line(%s,%s,%s,%s,%s)",
            (custody, line, qty, condition, actor),
        ).fetchone()[0]
        status = conn.execute(
            "SELECT status FROM qr_sklad.custody_records WHERE id=%s", (custody,)
        ).fetchone()[0]
        return ({"accepted": True, "custody_id": str(custody), "line_id": str(line),
                 "quantity": format(qty, "f"), "condition": condition,
                 "status": status, "event_id": str(event_id)}, event_id)

    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
                               command_type="custody.return.v1", payload=payload, operation=operation)


def return_from_workshop(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    custody_id: uuid.UUID, line_id: uuid.UUID, quantity: Any,
    condition: str, actor_user_id: uuid.UUID,
) -> IdempotentResult:
    """Record full/partial workshop return, including damaged or lost quantities."""
    return return_custody_line(
        connect, scope=scope, idempotency_key=idempotency_key,
        custody_id=custody_id, line_id=line_id, quantity=quantity,
        condition=condition, actor_user_id=actor_user_id,
    )


def start_inventory_session(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    location_id: uuid.UUID, actor_user_id: uuid.UUID, notes: str | None = None,
) -> IdempotentResult:
    location = _uuid(location_id, "location_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    payload = {"location_id": str(location), "notes": notes}

    def operation(conn):
        _require_active_actor(conn, actor)
        session_id = conn.execute(
            "SELECT qr_sklad.start_inventory_session(%s,%s,%s)",
            (location, actor, notes),
        ).fetchone()[0]
        status = conn.execute(
            "SELECT status FROM qr_sklad.inventory_sessions WHERE id=%s", (session_id,)
        ).fetchone()[0]
        _audit(conn, actor=actor, action="inventory.started", entity_type="inventory_session",
               entity_id=session_id, event_id=None, details={"location_id": str(location),
                                                             "status": status})
        return ({"accepted": True, "session_id": str(session_id), "status": status}, None)

    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
                               command_type="inventory.start.v1", payload=payload, operation=operation)


def count_inventory_line(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    session_id: uuid.UUID, line_id: uuid.UUID, counted_quantity: Any,
    actor_user_id: uuid.UUID, reason: str | None = None,
) -> IdempotentResult:
    session = _uuid(session_id, "session_id")
    line = _uuid(line_id, "line_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    if isinstance(counted_quantity, (float, bool)):
        raise CommandValidationError("counted_quantity must be a decimal string or Decimal, not float/bool")
    try:
        quantity = Decimal(str(counted_quantity))
    except (InvalidOperation, ValueError) as exc:
        raise CommandValidationError("counted_quantity must be a valid decimal") from exc
    if (not quantity.is_finite() or quantity < 0 or
            quantity > Decimal("99999999999999.999999") or
            quantity != quantity.quantize(Decimal("0.000001"))):
        raise CommandValidationError("counted_quantity must be non-negative, finite and within numeric(20,6)")
    if reason is not None and (not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000):
        raise CommandValidationError("reason must contain 1..1000 characters when provided")
    reason_value = reason.strip() if isinstance(reason, str) else None
    payload = {"session_id": str(session), "line_id": str(line),
               "counted_quantity": format(quantity, "f"), "reason": reason_value}

    def operation(conn):
        _require_active_actor(conn, actor)
        precision = conn.execute(
            """SELECT p.quantity_precision,il.counted_quantity
               FROM qr_sklad.inventory_lines il
               JOIN qr_sklad.stock_balances b ON b.id=il.stock_balance_id
               JOIN qr_sklad.products p ON p.id=b.product_id
               WHERE il.id=%s AND il.session_id=%s AND p.is_active
               FOR UPDATE OF il""",
            (line, session),
        ).fetchone()
        if precision is None:
            raise CommandValidationError("inventory line does not exist or product is inactive")
        previous_quantity = precision[1]
        if previous_quantity is not None and not reason_value:
            raise CommandValidationError("reason is required when recounting an inventory line")
        if quantity != quantity.quantize(Decimal(1).scaleb(-int(precision[0]))):
            raise CommandValidationError(f"product quantity precision is {precision[0]}")
        conn.execute("SELECT set_config('qr_sklad.inventory_count_reason', %s, true)",
                     (reason_value or "",))
        conn.execute("SELECT qr_sklad.count_inventory_line(%s,%s,%s,%s)",
                     (session, line, quantity, actor))
        _audit(conn, actor=actor, action="inventory.line_counted",
               entity_type="inventory_session", entity_id=session, event_id=None,
               details={"line_id": str(line),
                        "previous_counted_quantity": format(previous_quantity, "f") if previous_quantity is not None else None,
                        "counted_quantity": format(quantity, "f"), "reason": reason_value})
        status = conn.execute("SELECT status FROM qr_sklad.inventory_sessions WHERE id=%s",
                              (session,)).fetchone()[0]
        return ({"accepted": True, "session_id": str(session), "line_id": str(line),
                 "status": status, "counted_quantity": format(quantity, "f"),
                  "previous_counted_quantity": format(previous_quantity, "f") if previous_quantity is not None else None}, None)

    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
                               command_type="inventory.count_line.v1", payload=payload, operation=operation)


def review_inventory_session(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    session_id: uuid.UUID, actor_user_id: uuid.UUID,
) -> IdempotentResult:
    session = _uuid(session_id, "session_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    payload = {"session_id": str(session)}

    def operation(conn):
        _require_active_actor(conn, actor)
        conn.execute("SELECT qr_sklad.review_inventory_session(%s,%s)", (session, actor))
        _audit(conn, actor=actor, action="inventory.reviewed", entity_type="inventory_session",
               entity_id=session, event_id=None, details={})
        return ({"accepted": True, "session_id": str(session), "status": "reviewed"}, None)

    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
                               command_type="inventory.review.v1", payload=payload, operation=operation)


def post_inventory_session(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    session_id: uuid.UUID, actor_user_id: uuid.UUID,
) -> IdempotentResult:
    session = _uuid(session_id, "session_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    payload = {"session_id": str(session)}

    def operation(conn):
        _require_active_actor(conn, actor)
        event_id = conn.execute(
            "SELECT qr_sklad.post_inventory_session(%s,%s)", (session, actor)
        ).fetchone()[0]
        return ({"accepted": True, "session_id": str(session),
                 "status": "posted", "event_id": str(event_id)}, event_id)

    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
                               command_type="inventory.post.v1", payload=payload, operation=operation)


def _aware_timestamp(value: Any, field: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise CommandValidationError(f"{field} must be an ISO-8601 timestamp") from exc
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise CommandValidationError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def extend_custody(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    custody_id: uuid.UUID, expected_return_at: Any, actor_user_id: uuid.UUID,
) -> IdempotentResult:
    custody = _uuid(custody_id, "custody_id")
    expected = _aware_timestamp(expected_return_at, "expected_return_at")
    actor = _uuid(actor_user_id, "actor_user_id")
    payload = {"custody_id": str(custody), "expected_return_at": expected.isoformat()}

    def operation(conn):
        _require_active_actor(conn, actor)
        event_id = conn.execute(
            "SELECT qr_sklad.extend_custody(%s,%s,%s)", (custody, expected, actor)
        ).fetchone()[0]
        status = conn.execute(
            "SELECT status FROM qr_sklad.custody_records WHERE id=%s", (custody,)
        ).fetchone()[0]
        return ({"accepted": True, "custody_id": str(custody),
                 "expected_return_at": expected.isoformat(), "status": status,
                 "event_id": str(event_id)}, event_id)

    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
                               command_type="custody.extend.v1", payload=payload, operation=operation)


def mark_custody_overdue(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    custody_id: uuid.UUID, actor_user_id: uuid.UUID,
) -> IdempotentResult:
    custody = _uuid(custody_id, "custody_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    payload = {"custody_id": str(custody)}

    def operation(conn):
        _require_active_actor(conn, actor)
        event_id = conn.execute(
            "SELECT qr_sklad.mark_custody_overdue(%s,%s)", (custody, actor)
        ).fetchone()[0]
        status = conn.execute(
            "SELECT status FROM qr_sklad.custody_records WHERE id=%s", (custody,)
        ).fetchone()[0]
        return ({"accepted": True, "custody_id": str(custody), "status": status,
                 "changed": event_id is not None,
                 "event_id": str(event_id) if event_id else None}, event_id)

    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
                               command_type="custody.overdue.v1", payload=payload, operation=operation)


def close_custody(
    connect: ConnectionFactory, *, scope: str, idempotency_key: str,
    custody_id: uuid.UUID, actor_user_id: uuid.UUID,
) -> IdempotentResult:
    custody = _uuid(custody_id, "custody_id")
    actor = _uuid(actor_user_id, "actor_user_id")
    payload = {"custody_id": str(custody)}

    def operation(conn):
        _require_active_actor(conn, actor)
        event_id = conn.execute(
            "SELECT qr_sklad.close_custody(%s,%s)", (custody, actor)
        ).fetchone()[0]
        status = conn.execute(
            "SELECT status FROM qr_sklad.custody_records WHERE id=%s", (custody,)
        ).fetchone()[0]
        return ({"accepted": True, "custody_id": str(custody), "status": status,
                 "changed": event_id is not None,
                 "event_id": str(event_id) if event_id else None}, event_id)

    return execute_idempotent(connect, scope=scope, idempotency_key=idempotency_key,
                               command_type="custody.close.v1", payload=payload, operation=operation)
