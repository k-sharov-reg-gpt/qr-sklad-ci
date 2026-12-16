"""Executable reference model for QR-Sklad.

This is a deliberately small domain-test model, NOT production backend code.
Amounts use Decimal. Every public command requires an idempotency key.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, Tuple, Any


class DomainError(ValueError):
    """A business invariant or state transition was violated."""


def amount(value: Any) -> Decimal:
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception as exc:
        raise DomainError("Invalid decimal quantity") from exc
    if not result.is_finite() or result <= 0:
        raise DomainError("Quantity must be a finite positive decimal")
    return result


@dataclass
class Reservation:
    sku: str
    location: str
    remaining: Decimal
    status: str = "active"


@dataclass
class Transfer:
    sku: str
    source: str
    destination: str
    transit: str
    sent: Decimal = Decimal("0")
    received: Decimal = Decimal("0")


class WarehouseModel:
    """Minimal reference ledger for one SKU per transfer/reservation line.

    Multi-SKU business documents are represented as several linked lines in
    this model. A real backend must commit all lines in one database transaction.
    """

    def __init__(self) -> None:
        self.balances: Dict[Tuple[str, str], Decimal] = {}
        self.reservations: Dict[str, Reservation] = {}
        self.transfers: Dict[str, Transfer] = {}
        self.events: list[dict] = []
        self._idempotency: Dict[str, tuple] = {}

    def balance(self, sku: str, location: str) -> Decimal:
        return self.balances.get((sku, location), Decimal("0"))

    def reserved(self, sku: str, location: str) -> Decimal:
        return sum(
            (r.remaining for r in self.reservations.values()
             if r.status == "active" and r.sku == sku and r.location == location),
            Decimal("0"),
        )

    def free(self, sku: str, location: str) -> Decimal:
        return self.balance(sku, location) - self.reserved(sku, location)

    def _once(self, key: str, signature: tuple) -> bool:
        if not key or not key.strip():
            raise DomainError("idempotency key is required")
        previous = self._idempotency.get(key)
        if previous is not None:
            if previous != signature:
                raise DomainError("idempotency key reused with different command")
            return False
        return True

    def _remember(self, key: str, signature: tuple) -> None:
        self._idempotency[key] = signature

    def _move(self, sku: str, source: str, destination: str, qty: Decimal) -> None:
        if source == destination:
            raise DomainError("source and destination must differ")
        if self.balance(sku, source) < qty:
            raise DomainError("insufficient physical stock")
        self.balances[(sku, source)] = self.balance(sku, source) - qty
        self.balances[(sku, destination)] = self.balance(sku, destination) + qty
        if self.balance(sku, source) < 0 or self.balance(sku, destination) < 0:
            raise AssertionError("negative stock invariant broken")

    def receive(self, key: str, sku: str, location: str, quantity: Any) -> None:
        qty = amount(quantity)
        sig = ("receive", sku, location, qty)
        if not self._once(key, sig):
            return
        self.balances[(sku, location)] = self.balance(sku, location) + qty
        self._remember(key, sig)
        self.events.append({"type": "receipt", "sku": sku, "location": location, "qty": qty})

    def dispatch_transfer(
        self, key: str, transfer_id: str, sku: str,
        source: str, destination: str, quantity: Any
    ) -> None:
        qty = amount(quantity)
        transit = "TRANSIT:" + transfer_id
        sig = ("dispatch", transfer_id, sku, source, destination, qty)
        if not self._once(key, sig):
            return
        t = self.transfers.get(transfer_id)
        if t is not None and (t.sku, t.source, t.destination) != (sku, source, destination):
            raise DomainError("transfer identity/route mismatch")
        if self.free(sku, source) < qty:
            raise DomainError("dispatch would consume reserved stock")
        if t is None:
            t = Transfer(sku, source, destination, transit)
            self.transfers[transfer_id] = t
        self._move(sku, source, transit, qty)
        t.sent += qty
        self._remember(key, sig)
        self.events.append({"type": "transfer_dispatch", "id": transfer_id, "qty": qty})

    def receive_transfer(self, key: str, transfer_id: str, quantity: Any) -> None:
        qty = amount(quantity)
        t = self.transfers.get(transfer_id)
        if t is None:
            raise DomainError("unknown transfer")
        sig = ("transfer_receipt", transfer_id, qty)
        if not self._once(key, sig):
            return
        if t.received + qty > t.sent:
            raise DomainError("received quantity exceeds dispatched quantity")
        self._move(t.sku, t.transit, t.destination, qty)
        t.received += qty
        self._remember(key, sig)
        self.events.append({"type": "transfer_receipt", "id": transfer_id, "qty": qty})

    def reserve(self, key: str, reservation_id: str, sku: str, location: str, quantity: Any) -> None:
        qty = amount(quantity)
        sig = ("reserve", reservation_id, sku, location, qty)
        if not self._once(key, sig):
            return
        if location.startswith("TRANSIT:"):
            raise DomainError("cannot reserve stock while it is in transit")
        if reservation_id in self.reservations:
            raise DomainError("reservation already exists")
        if self.free(sku, location) < qty:
            raise DomainError("insufficient free stock")
        self.reservations[reservation_id] = Reservation(sku, location, qty)
        self._remember(key, sig)
        self.events.append({"type": "reserve", "id": reservation_id, "qty": qty})

    def release_reservation(self, key: str, reservation_id: str) -> None:
        # Do not include mutable reservation state in the command signature:
        # an exact retry must match even after the first call changed the state.
        sig = ("release", reservation_id)
        if not self._once(key, sig):
            return
        r = self.reservations.get(reservation_id)
        if r is None or r.status != "active":
            raise DomainError("reservation is not active")
        r.remaining = Decimal("0")
        r.status = "released"
        self._remember(key, sig)
        self.events.append({"type": "reservation_release", "id": reservation_id})

    def fulfill_reservation(self, key: str, reservation_id: str, quantity: Any, destination: str) -> None:
        qty = amount(quantity)
        sig = ("fulfill", reservation_id, qty, destination)
        if not self._once(key, sig):
            return
        r = self.reservations.get(reservation_id)
        if r is None or r.status != "active":
            raise DomainError("reservation is not active")
        if qty > r.remaining:
            raise DomainError("fulfillment exceeds reserved quantity")
        # Physical movement and reservation reduction form one atomic model step.
        self._move(r.sku, r.location, destination, qty)
        r.remaining -= qty
        if r.remaining == 0:
            r.status = "fulfilled"
        self._remember(key, sig)
        self.events.append({"type": "issue", "reservation": reservation_id, "qty": qty, "destination": destination})

    def return_from_custody(self, key: str, sku: str, custody_location: str, stock_location: str, quantity: Any) -> None:
        qty = amount(quantity)
        sig = ("custody_return", sku, custody_location, stock_location, qty)
        if not self._once(key, sig):
            return
        if self.free(sku, custody_location) < qty:
            raise DomainError("return would consume reserved custody stock")
        self._move(sku, custody_location, stock_location, qty)
        self._remember(key, sig)
        self.events.append({"type": "custody_return", "sku": sku, "qty": qty})

    def consume_from_custody(self, key: str, sku: str, custody_location: str, quantity: Any) -> None:
        qty = amount(quantity)
        sig = ("custody_consume", sku, custody_location, qty)
        if not self._once(key, sig):
            return
        if self.free(sku, custody_location) < qty:
            raise DomainError("consumption would consume reserved custody stock")
        self.balances[(sku, custody_location)] = self.balance(sku, custody_location) - qty
        self._remember(key, sig)
        self.events.append({"type": "consumption_confirmed", "sku": sku, "qty": qty})

    def correct(self, key: str, sku: str, location: str, delta: Any, reason: str) -> None:
        try:
            change = delta if isinstance(delta, Decimal) else Decimal(str(delta))
        except Exception as exc:
            raise DomainError("invalid correction delta") from exc
        if not change.is_finite() or change == 0 or not reason.strip():
            raise DomainError("nonzero finite delta and correction reason are required")
        sig = ("correction", sku, location, change, reason.strip())
        if not self._once(key, sig):
            return
        if self.balance(sku, location) + change < self.reserved(sku, location):
            raise DomainError("correction would consume reserved or unavailable stock")
        self.balances[(sku, location)] = self.balance(sku, location) + change
        self._remember(key, sig)
        self.events.append({"type": "correction", "sku": sku, "location": location, "delta": change, "reason": reason.strip()})

    def assert_invariants(self) -> None:
        assert all(qty >= 0 for qty in self.balances.values())
        for (sku, location), qty in self.balances.items():
            assert self.reserved(sku, location) <= qty
        for transfer in self.transfers.values():
            assert transfer.received <= transfer.sent
            assert self.balance(transfer.sku, transfer.transit) == transfer.sent - transfer.received
