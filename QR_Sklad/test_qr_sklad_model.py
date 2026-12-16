"""Deterministic and combinatorial tests for the QR-Sklad reference model."""
import itertools
import random
import unittest
from decimal import Decimal

from qr_sklad_model import DomainError, WarehouseModel


class WarehouseModelTests(unittest.TestCase):
    def setUp(self):
        self.w = WarehouseModel()
        self.w.receive("r-1", "BOLT", "FLOOR2-A1", "100")

    def test_partial_transfer_and_receipt(self):
        self.w.dispatch_transfer("d-1", "T1", "BOLT", "FLOOR2-A1", "FLOOR1", "30")
        self.w.receive_transfer("tr-1", "T1", "12")
        self.assertEqual(self.w.balance("BOLT", "FLOOR2-A1"), Decimal("70"))
        self.assertEqual(self.w.balance("BOLT", "FLOOR1"), Decimal("12"))
        self.assertEqual(self.w.balance("BOLT", "TRANSIT:T1"), Decimal("18"))
        self.w.assert_invariants()

    def test_cannot_receive_more_than_dispatched(self):
        self.w.dispatch_transfer("d-1", "T1", "BOLT", "FLOOR2-A1", "FLOOR1", "10")
        with self.assertRaises(DomainError):
            self.w.receive_transfer("tr-1", "T1", "11")

    def test_reserve_does_not_move_physical_stock(self):
        self.w.reserve("res-1", "R1", "BOLT", "FLOOR2-A1", "60")
        self.assertEqual(self.w.balance("BOLT", "FLOOR2-A1"), Decimal("100"))
        self.assertEqual(self.w.free("BOLT", "FLOOR2-A1"), Decimal("40"))
        with self.assertRaises(DomainError):
            self.w.reserve("res-2", "R2", "BOLT", "FLOOR2-A1", "41")

    def test_partial_fulfillment_moves_stock_and_reduces_reserve(self):
        self.w.reserve("res-1", "R1", "BOLT", "FLOOR2-A1", "60")
        self.w.fulfill_reservation("ful-1", "R1", "25", "WORKSHOP")
        self.assertEqual(self.w.balance("BOLT", "FLOOR2-A1"), Decimal("75"))
        self.assertEqual(self.w.reserved("BOLT", "FLOOR2-A1"), Decimal("35"))
        self.assertEqual(self.w.balance("BOLT", "WORKSHOP"), Decimal("25"))
        self.w.assert_invariants()

    def test_idempotent_replay_does_not_duplicate_movement(self):
        self.w.receive("same-key", "NUT", "FLOOR1", "5")
        self.w.receive("same-key", "NUT", "FLOOR1", "5")
        self.assertEqual(self.w.balance("NUT", "FLOOR1"), Decimal("5"))
        with self.assertRaises(DomainError):
            self.w.receive("same-key", "NUT", "FLOOR1", "6")

    def test_partial_custody_return_and_separate_consumption(self):
        self.w.receive("r-2", "BEARING", "STOCK", "8")
        self.w.dispatch_transfer("d-2", "T2", "BEARING", "STOCK", "CUSTODY:CASE7", "8")
        self.w.receive_transfer("tr-2", "T2", "8")
        self.w.return_from_custody("ret-1", "BEARING", "CUSTODY:CASE7", "STOCK", "3")
        self.w.consume_from_custody("use-1", "BEARING", "CUSTODY:CASE7", "2")
        self.assertEqual(self.w.balance("BEARING", "STOCK"), Decimal("3"))
        self.assertEqual(self.w.balance("BEARING", "CUSTODY:CASE7"), Decimal("3"))
        self.w.assert_invariants()

    def test_correction_requires_reason_and_no_negative_stock(self):
        with self.assertRaises(DomainError):
            self.w.correct("c-1", "BOLT", "FLOOR2-A1", "-101", "count")
        with self.assertRaises(DomainError):
            self.w.correct("c-2", "BOLT", "FLOOR2-A1", "-1", " ")
        self.w.correct("c-3", "BOLT", "FLOOR2-A1", "-2", "inventory count")
        self.assertEqual(self.w.balance("BOLT", "FLOOR2-A1"), Decimal("98"))

    def test_zero_negative_and_nan_quantities_are_rejected(self):
        for qty in ("0", "-1", "NaN", "Infinity"):
            with self.subTest(qty=qty), self.assertRaises(DomainError):
                self.w.receive("bad-" + qty, "X", "A", qty)

    def test_failed_command_does_not_burn_idempotency_key(self):
        self.w.reserve("res-1", "R1", "BOLT", "FLOOR2-A1", "90")
        with self.assertRaises(DomainError):
            self.w.dispatch_transfer("try-key", "T1", "BOLT", "FLOOR2-A1", "FLOOR1", "20")
        # Same key is reusable after the rejected command because no event committed.
        self.w.dispatch_transfer("try-key", "T1", "BOLT", "FLOOR2-A1", "FLOOR1", "10")
        self.w.assert_invariants()

    def test_correction_cannot_reduce_reserved_stock(self):
        self.w.reserve("res-1", "R1", "BOLT", "FLOOR2-A1", "80")
        with self.assertRaises(DomainError):
            self.w.correct("correction", "BOLT", "FLOOR2-A1", "-30", "count discrepancy")
        self.assertEqual(self.w.balance("BOLT", "FLOOR2-A1"), Decimal("100"))


    def test_release_reservation_replay_after_state_change_is_idempotent(self):
        self.w.reserve("reserve", "R-release", "BOLT", "FLOOR2-A1", "20")
        self.w.release_reservation("release-key", "R-release")
        event_count = len(self.w.events)
        self.w.release_reservation("release-key", "R-release")
        self.assertEqual(len(self.w.events), event_count)
        self.assertEqual(self.w.reserved("BOLT", "FLOOR2-A1"), Decimal("0"))
        self.assertEqual(self.w.reservations["R-release"].status, "released")

    def test_fulfill_reservation_replay_after_partial_fulfillment_is_idempotent(self):
        self.w.reserve("reserve", "R-fulfill", "BOLT", "FLOOR2-A1", "20")
        self.w.fulfill_reservation("fulfill-key", "R-fulfill", "5", "WORKSHOP")
        event_count = len(self.w.events)
        stock = self.w.balance("BOLT", "WORKSHOP")
        self.w.fulfill_reservation("fulfill-key", "R-fulfill", "5", "WORKSHOP")
        self.assertEqual(len(self.w.events), event_count)
        self.assertEqual(self.w.balance("BOLT", "WORKSHOP"), stock)
        self.assertEqual(self.w.reservations["R-fulfill"].remaining, Decimal("15"))

    def test_fulfill_full_reservation_replay_after_completion_is_idempotent(self):
        self.w.reserve("reserve", "R-full", "BOLT", "FLOOR2-A1", "7")
        self.w.fulfill_reservation("fulfill-key", "R-full", "7", "WORKSHOP")
        event_count = len(self.w.events)
        self.w.fulfill_reservation("fulfill-key", "R-full", "7", "WORKSHOP")
        self.assertEqual(len(self.w.events), event_count)
        self.assertEqual(self.w.reservations["R-full"].status, "fulfilled")

    def test_reservation_replay_key_cannot_be_reused_for_different_command(self):
        self.w.reserve("reserve", "R-key", "BOLT", "FLOOR2-A1", "10")
        self.w.fulfill_reservation("fulfill-key", "R-key", "3", "WORKSHOP")
        with self.assertRaises(DomainError):
            self.w.fulfill_reservation("fulfill-key", "R-key", "4", "WORKSHOP")
        with self.assertRaises(DomainError):
            self.w.release_reservation("fulfill-key", "R-key")


    def test_transfer_dispatch_and_receipt_replays_do_not_duplicate_effects(self):
        self.w.dispatch_transfer("dispatch-key", "T-replay", "BOLT", "FLOOR2-A1", "FLOOR1", "20")
        dispatch_events = len(self.w.events)
        source_after_dispatch = self.w.balance("BOLT", "FLOOR2-A1")
        transit_after_dispatch = self.w.balance("BOLT", "TRANSIT:T-replay")
        self.w.dispatch_transfer("dispatch-key", "T-replay", "BOLT", "FLOOR2-A1", "FLOOR1", "20")
        self.assertEqual(len(self.w.events), dispatch_events)
        self.assertEqual(self.w.balance("BOLT", "FLOOR2-A1"), source_after_dispatch)
        self.assertEqual(self.w.balance("BOLT", "TRANSIT:T-replay"), transit_after_dispatch)

        self.w.receive_transfer("receipt-key", "T-replay", "8")
        receipt_events = len(self.w.events)
        destination_after_receipt = self.w.balance("BOLT", "FLOOR1")
        transit_after_receipt = self.w.balance("BOLT", "TRANSIT:T-replay")
        self.w.receive_transfer("receipt-key", "T-replay", "8")
        self.assertEqual(len(self.w.events), receipt_events)
        self.assertEqual(self.w.balance("BOLT", "FLOOR1"), destination_after_receipt)
        self.assertEqual(self.w.balance("BOLT", "TRANSIT:T-replay"), transit_after_receipt)
        self.w.assert_invariants()

    def test_custody_and_correction_replays_do_not_duplicate_effects(self):
        self.w.receive("bearing-seed", "BEARING", "STOCK", "8")
        self.w.dispatch_transfer("bearing-dispatch", "T-bearing", "BEARING", "STOCK", "CUSTODY:CASE9", "8")
        self.w.receive_transfer("bearing-receipt", "T-bearing", "8")

        self.w.return_from_custody("return-key", "BEARING", "CUSTODY:CASE9", "STOCK", "3")
        return_events = len(self.w.events)
        self.w.return_from_custody("return-key", "BEARING", "CUSTODY:CASE9", "STOCK", "3")
        self.assertEqual(len(self.w.events), return_events)
        self.assertEqual(self.w.balance("BEARING", "STOCK"), Decimal("3"))
        self.assertEqual(self.w.balance("BEARING", "CUSTODY:CASE9"), Decimal("5"))

        self.w.consume_from_custody("consume-key", "BEARING", "CUSTODY:CASE9", "2")
        consume_events = len(self.w.events)
        self.w.consume_from_custody("consume-key", "BEARING", "CUSTODY:CASE9", "2")
        self.assertEqual(len(self.w.events), consume_events)
        self.assertEqual(self.w.balance("BEARING", "CUSTODY:CASE9"), Decimal("3"))

        self.w.correct("correction-key", "BEARING", "STOCK", "4", "verified count")
        correction_events = len(self.w.events)
        self.w.correct("correction-key", "BEARING", "STOCK", "4", "verified count")
        self.assertEqual(len(self.w.events), correction_events)
        self.assertEqual(self.w.balance("BEARING", "STOCK"), Decimal("7"))
        self.w.assert_invariants()

    def test_idempotency_key_is_global_across_command_types(self):
        self.w.receive("global-key", "NUT", "FLOOR1", "5")
        event_count = len(self.w.events)
        with self.assertRaises(DomainError):
            self.w.dispatch_transfer("global-key", "T-global", "BOLT", "FLOOR2-A1", "FLOOR1", "1")
        self.assertEqual(len(self.w.events), event_count)
        self.assertEqual(self.w.balance("BOLT", "FLOOR2-A1"), Decimal("100"))
        self.assertEqual(self.w.balance("NUT", "FLOOR1"), Decimal("5"))



    def test_reservations_are_rejected_while_stock_is_in_transit(self):
        self.w.dispatch_transfer("dispatch-transit", "T-transit", "BOLT", "FLOOR2-A1", "FLOOR1", "10")
        with self.assertRaises(DomainError):
            self.w.reserve("reserve-transit", "R-transit", "BOLT", "TRANSIT:T-transit", "1")
        self.w.reserve("reserve-transit", "R-transit", "BOLT", "FLOOR2-A1", "1")
        self.w.assert_invariants()

    def test_custody_return_cannot_consume_reserved_quantity(self):
        self.w.receive("custody-seed", "BEARING", "CUSTODY:CASE1", "10")
        self.w.reserve("custody-reserve", "R-custody-return", "BEARING", "CUSTODY:CASE1", "7")
        with self.assertRaises(DomainError):
            self.w.return_from_custody("custody-return", "BEARING", "CUSTODY:CASE1", "STOCK", "4")
        self.w.return_from_custody("custody-return", "BEARING", "CUSTODY:CASE1", "STOCK", "3")
        self.assertEqual(self.w.balance("BEARING", "CUSTODY:CASE1"), Decimal("7"))
        self.assertEqual(self.w.reserved("BEARING", "CUSTODY:CASE1"), Decimal("7"))
        self.assertEqual(self.w.balance("BEARING", "STOCK"), Decimal("3"))
        self.w.assert_invariants()

    def test_custody_consumption_cannot_consume_reserved_quantity(self):
        self.w.receive("custody-seed", "BEARING", "CUSTODY:CASE2", "10")
        self.w.reserve("custody-reserve", "R-custody-consume", "BEARING", "CUSTODY:CASE2", "7")
        with self.assertRaises(DomainError):
            self.w.consume_from_custody("custody-consume", "BEARING", "CUSTODY:CASE2", "4")
        self.w.consume_from_custody("custody-consume", "BEARING", "CUSTODY:CASE2", "3")
        self.assertEqual(self.w.balance("BEARING", "CUSTODY:CASE2"), Decimal("7"))
        self.assertEqual(self.w.reserved("BEARING", "CUSTODY:CASE2"), Decimal("7"))
        self.w.assert_invariants()


class BoundedCombinatorialTests(unittest.TestCase):
    def test_all_small_receipt_transfer_and_partial_receipt_combinations(self):
        # Exhaustive finite matrix: 2 SKUs x 2 source locations x 3 sent
        # quantities x 3 receipt quantities, excluding impossible receipts.
        cases = 0
        for sku, source, sent, received in itertools.product(
            ("A", "B"), ("S1", "S2"), (1, 2, 3), (1, 2, 3)
        ):
            if received > sent:
                continue
            w = WarehouseModel()
            w.receive("seed", sku, source, 5)
            w.dispatch_transfer("dispatch", "T", sku, source, "DEST", sent)
            w.receive_transfer("receipt", "T", received)
            self.assertEqual(w.balance(sku, source), Decimal(5 - sent))
            self.assertEqual(w.balance(sku, "DEST"), Decimal(received))
            self.assertEqual(w.balance(sku, "TRANSIT:T"), Decimal(sent - received))
            w.assert_invariants()
            cases += 1
        self.assertEqual(cases, 24)

    def test_reproducible_random_valid_command_sequences(self):
        rng = random.Random(20261209)
        for run in range(100):
            w = WarehouseModel()
            w.receive(f"seed-{run}", "X", "A", 100)
            for step in range(30):
                free = w.free("X", "A")
                if free > 0 and rng.random() < 0.45:
                    qty = Decimal(rng.randint(1, int(free)))
                    w.reserve(f"r-{run}-{step}", f"R-{run}-{step}", "X", "A", qty)
                else:
                    active = [(rid, r) for rid, r in w.reservations.items() if r.status == "active" and r.remaining > 0]
                    if active:
                        rid, reservation = rng.choice(active)
                        qty = Decimal(rng.randint(1, int(reservation.remaining)))
                        w.fulfill_reservation(f"f-{run}-{step}", rid, qty, "WORKSHOP")
                w.assert_invariants()


# Stateful property-based testing complements the deterministic regression matrix.
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule


class ReservationReplayStateMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.w = WarehouseModel()
        self.w.receive("seed", "STATEFUL", "A", "100")
        self.next_id = 0

    @rule(qty=st.integers(min_value=1, max_value=100))
    def reserve_release_and_replay(self, qty):
        if self.w.free("STATEFUL", "A") < qty:
            return
        self.next_id += 1
        rid = f"R-{self.next_id}"
        self.w.reserve(f"reserve-{self.next_id}", rid, "STATEFUL", "A", qty)
        key = f"release-{self.next_id}"
        self.w.release_reservation(key, rid)
        count = len(self.w.events)
        self.w.release_reservation(key, rid)
        assert len(self.w.events) == count

    @rule(qty=st.integers(min_value=1, max_value=100))
    def reserve_fulfill_and_replay(self, qty):
        if self.w.free("STATEFUL", "A") < qty:
            return
        self.next_id += 1
        rid = f"F-{self.next_id}"
        self.w.reserve(f"reserve-{self.next_id}", rid, "STATEFUL", "A", qty)
        key = f"fulfill-{self.next_id}"
        self.w.fulfill_reservation(key, rid, qty, "WORKSHOP")
        count = len(self.w.events)
        stock = self.w.balance("STATEFUL", "WORKSHOP")
        self.w.fulfill_reservation(key, rid, qty, "WORKSHOP")
        assert len(self.w.events) == count
        assert self.w.balance("STATEFUL", "WORKSHOP") == stock

    @invariant()
    def ledger_invariants_hold(self):
        self.w.assert_invariants()


TestReservationReplayStateMachine = ReservationReplayStateMachine.TestCase
TestReservationReplayStateMachine.settings = settings(max_examples=60, stateful_step_count=25, deadline=None)


if __name__ == "__main__":
    unittest.main()
