# Copyright (c) 2018, Aakvatech and Contributors
# See license.txt

import unittest
from unittest.mock import patch

from frappe import _dict

from propms.property_management_solution.doctype.lease.lease import (
	LIVE_LEASE_STATUSES,
	is_lease_period_overlapping,
)


def make_lease(start_date, end_date=None, skip_end_date=0):
	return _dict(start_date=start_date, end_date=end_date, skip_end_date=skip_end_date)


class TestLeasePeriodOverlap(unittest.TestCase):
	def test_successor_starting_before_end_overlaps(self):
		"""MV-206-001-02 vs. MV-206-001-03: successor starts inside the running lease."""
		lease = make_lease("2024-12-01", "2026-11-30")
		self.assertTrue(is_lease_period_overlapping(lease, make_lease("2026-11-01")))

	def test_successor_starting_after_end_does_not_overlap(self):
		lease = make_lease("2024-12-01", "2026-11-30")
		self.assertFalse(is_lease_period_overlapping(lease, make_lease("2026-12-01", "2028-11-30")))

	def test_predecessor_ending_before_start_does_not_overlap(self):
		lease = make_lease("2024-12-01", "2026-11-30")
		self.assertFalse(is_lease_period_overlapping(lease, make_lease("2022-12-01", "2024-11-30")))

	def test_shared_boundary_day_overlaps(self):
		lease = make_lease("2024-12-01", "2026-11-30")
		self.assertTrue(is_lease_period_overlapping(lease, make_lease("2026-11-30", "2027-11-30")))

	def test_open_ended_lease_overlaps_later_lease(self):
		lease = make_lease("2024-12-01")
		self.assertTrue(is_lease_period_overlapping(lease, make_lease("2030-01-01", "2031-01-01")))

	def test_skipped_end_date_counts_as_open_ended(self):
		lease = make_lease("2024-12-01", "2025-11-30", skip_end_date=1)
		self.assertTrue(is_lease_period_overlapping(lease, make_lease("2026-01-01", "2026-12-31")))
		other = make_lease("2020-01-01", "2020-12-31", skip_end_date=1)
		self.assertTrue(is_lease_period_overlapping(make_lease("2024-12-01", "2025-11-30"), other))

	def test_only_live_statuses_count(self):
		for status in ("Draft", "Not Materialized", "Terminated", "Expired", "Closed"):
			self.assertNotIn(status, LIVE_LEASE_STATUSES)


class TestLeaseInvoiceOverlap(unittest.TestCase):
	def setUp(self):
		from propms import lease_invoice

		self.module = lease_invoice
		self.leases = {
			name: _dict(
				property="PROPERTY-001",
				lease_status="Active",
				docstatus=0,
				start_date="2026-01-01",
				end_date="2026-12-31",
				skip_end_date=0,
				renewed_from=None,
				amended_from=None,
			)
			for name in ("NEW", "OLD", "THIRD", "ANCESTOR")
		}
		self.property_limit = 2
		self.system_limit = 1
		self.invoices = []
		self.invoice_items = {}
		self.patches = [
			patch.object(lease_invoice.frappe.db, "get_value", side_effect=self.get_value),
			patch.object(lease_invoice.frappe.db, "get_values", side_effect=self.get_values),
			patch.object(
				lease_invoice.frappe.db,
				"get_single_value",
				side_effect=lambda *args: self.system_limit,
			),
		]
		for p in self.patches:
			p.start()
			self.addCleanup(p.stop)

	def get_value(self, doctype, name, fieldname, **kwargs):
		if doctype == "Lease":
			self.assertIsInstance(fieldname, list)
			return self.leases.get(name)
		if doctype == "Property":
			self.assertEqual(fieldname, "max_active_leases")
			self.assertTrue(kwargs["for_update"])
			return self.property_limit
		if doctype == "Lease Status":
			self.assertEqual(fieldname, "is_active_lease")
			return int(name == "Active")
		self.fail(f"Unexpected lookup: {doctype} {fieldname}")

	def get_values(self, doctype, filters, fieldname, **kwargs):
		self.assertTrue(kwargs["for_update"])
		if doctype == "Sales Invoice":
			self.assertEqual(filters["docstatus"], ["<", 2])
			self.assertEqual(filters["customer"], "Customer A")
			self.assertEqual(filters["from_date"], ["<=", "2026-11-30"])
			self.assertEqual(filters["to_date"], [">=", "2026-11-01"])
			return self.invoices
		if doctype == "Sales Invoice Item":
			self.assertEqual(fieldname, "item_code")
			return self.invoice_items[filters["parent"]]
		self.fail(f"Unexpected list: {doctype}")

	def add_invoice(self, lease, item="Rent"):
		name = f"INV-{len(self.invoices) + 1}"
		self.invoices.append(
			_dict(name=name, lease=lease, from_date="2026-11-01", to_date="2026-11-30")
		)
		self.invoice_items[name] = [item]

	def check_overlap(self, doctype="Sales Invoice"):
		return self.module._assert_no_period_overlap(
			doctype, "NEW", "Customer A", "2026-11-01", "2026-11-30", [{"item_code": "Rent"}]
		)

	def assert_blocked(self):
		import frappe

		with self.assertRaises(frappe.ValidationError):
			self.check_overlap()

	def test_second_independent_lease_is_allowed(self):
		self.add_invoice("OLD")
		self.check_overlap()

	def test_same_lease_always_blocked_even_with_increased_limit(self):
		self.property_limit = 10
		self.add_invoice("NEW")
		self.assert_blocked()

	def test_third_distinct_lease_exceeds_limit(self):
		self.add_invoice("OLD")
		self.add_invoice("THIRD")
		self.assert_blocked()

	def test_count_distinct_leases_not_number_of_invoices(self):
		self.add_invoice("OLD")
		self.add_invoice("OLD")
		self.check_overlap()

	def test_property_override_and_system_fallback(self):
		self.add_invoice("OLD")
		self.property_limit = 0
		self.assert_blocked()
		self.system_limit = 2
		self.check_overlap()
		self.property_limit = 1
		self.assert_blocked()

	def test_different_item_or_property_is_not_a_duplicate(self):
		self.property_limit = 1
		self.add_invoice("OLD", item="Utilities")
		self.add_invoice("THIRD")
		self.leases["THIRD"].property = "OTHER-PROPERTY"
		self.check_overlap()

	def test_renewal_and_amendment_lineage_remain_blocked(self):
		self.add_invoice("OLD")
		for field in ("renewed_from", "amended_from"):
			with self.subTest(field=field):
				self.leases["NEW"][field] = "ANCESTOR"
				self.leases["ANCESTOR"][field] = "OLD"
				self.assert_blocked()
				self.leases["NEW"][field] = None
				self.leases["ANCESTOR"][field] = None

	def test_closed_or_out_of_contract_lease_not_exempt(self):
		self.add_invoice("OLD")
		self.leases["OLD"].lease_status = "Closed"
		self.assert_blocked()
		self.leases["OLD"].lease_status = "Active"
		self.leases["OLD"].end_date = "2026-10-31"
		self.assert_blocked()

	def test_open_ended_and_valid_expired_leases(self):
		self.add_invoice("OLD")
		self.leases["OLD"].end_date = "2026-10-31"
		self.leases["OLD"].skip_end_date = 1
		self.check_overlap()
		self.leases["OLD"].skip_end_date = 0
		self.leases["OLD"].end_date = "2026-12-31"
		self.leases["OLD"].lease_status = "Expired"
		self.check_overlap()

	def test_sales_order_behavior_is_unchanged(self):
		self.add_invoice("NEW")
		self.check_overlap("Sales Order")

	def test_exact_retry_reuses_existing_invoice_for_same_lease(self):
		items = [{"item_code": "Rent", "qty": 1, "rate": 100}]
		from types import SimpleNamespace

		invoice = SimpleNamespace(items=items)
		with (
			patch.object(self.module.frappe, "get_all", return_value=["INV-1"]) as get_all,
			patch.object(self.module.frappe, "get_doc", return_value=invoice),
		):
			self.assertIs(
				self.module._existing_invoice(
					"Sales Invoice", "NEW", "Customer A", "TZS", "2026-11-01", "2026-11-30", items
				),
				invoice,
			)
			self.assertEqual(get_all.call_args.kwargs["filters"]["lease"], "NEW")
