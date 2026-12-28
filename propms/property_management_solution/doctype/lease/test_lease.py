# Copyright (c) 2018, Aakvatech and Contributors
# See license.txt

import unittest
from unittest.mock import patch

from frappe import _dict

from propms.lease_status_utils import (
	get_active_lease_statuses,
	get_overlap_blocking_statuses,
	is_active_lease_status,
)
from propms.property_management_solution.doctype.lease.lease import (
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


class TestLeaseStatusClassification(unittest.TestCase):
	@patch("propms.lease_status_utils.frappe.get_all")
	def test_active_statuses_are_read_from_master(self, get_all):
		get_all.return_value = ["Active", "Adendum to Previous Lease", "Vacating"]
		self.assertIn("Adendum to Previous Lease", get_active_lease_statuses())
		get_all.assert_called_once_with("Lease Status", filters={"is_active_lease": 1}, pluck="name")

	@patch("propms.lease_status_utils.frappe.get_all")
	def test_overlap_statuses_are_independent(self, get_all):
		get_all.return_value = ["Upcoming", "Active"]
		self.assertIn("Upcoming", get_overlap_blocking_statuses())
		get_all.assert_called_once_with(
			"Lease Status", filters={"blocks_overlapping_leases": 1}, pluck="name"
		)

	@patch("propms.lease_status_utils.frappe.db.get_value")
	def test_lease_status_flag(self, get_value):
		get_value.return_value = 1
		self.assertTrue(is_active_lease_status("Adendum to Previous Lease"))
		get_value.assert_called_once_with("Lease Status", "Adendum to Previous Lease", "is_active_lease")
		self.assertFalse(is_active_lease_status(None))


class TestRenewalAttachmentLinks(unittest.TestCase):
	@patch("propms.property_management_solution.doctype.lease.lease.frappe.get_all")
	@patch("propms.property_management_solution.doctype.lease.lease.frappe.get_doc")
	def test_reuses_file_url_and_skips_existing_links(self, get_doc, get_all):
		from propms.property_management_solution.doctype.lease.lease import copy_renewal_attachment_links

		source = _dict(company="Homestay", lease_customer="Customer A")
		renewal = _dict(company="Homestay", lease_customer="Customer A", renewed_from="OLD")
		file = unittest.mock.MagicMock()
		file.name = "FILE-NEW"
		get_doc.side_effect = lambda doctype, name: {
			("Lease", "OLD"): source,
			("Lease", "NEW"): renewal,
			("File", "FILE-NEW"): file,
		}[(doctype, name)]
		get_all.side_effect = [
			[
				_dict(name="FILE-OLD", file_url="/private/files/old.pdf", attached_to_field=None),
				_dict(name="FILE-NEW", file_url="/private/files/new.pdf", attached_to_field=None),
			],
			[_dict(file_url="/private/files/old.pdf", attached_to_field=None)],
		]
		self.assertEqual(copy_renewal_attachment_links("OLD", "NEW"), 1)
		file.create_attachment_copy.assert_called_once_with(
			"Lease", "NEW", attached_to_field=None, ignore_permissions=True
		)

	@patch("propms.property_management_solution.doctype.lease.lease.frappe.get_doc")
	def test_rejects_cross_customer_renewal(self, get_doc):
		import frappe

		from propms.property_management_solution.doctype.lease.lease import copy_renewal_attachment_links

		get_doc.side_effect = [
			_dict(company="Homestay", lease_customer="Customer A"),
			_dict(company="Homestay", lease_customer="Customer B", renewed_from="OLD"),
		]
		with self.assertRaises(frappe.ValidationError):
			copy_renewal_attachment_links("OLD", "NEW")


class TestAutomaticLeaseExpiryFlag(unittest.TestCase):
	@patch("propms.property_management_solution.doctype.lease.lease.frappe.db.get_single_value")
	def test_default_enabled_for_existing_sites(self, get_single_value):
		from propms.property_management_solution.doctype.lease.lease import is_automatic_lease_expiry_enabled

		get_single_value.return_value = None
		self.assertTrue(is_automatic_lease_expiry_enabled())
		get_single_value.return_value = "1"
		self.assertTrue(is_automatic_lease_expiry_enabled())
		get_single_value.return_value = "0"
		self.assertFalse(is_automatic_lease_expiry_enabled())

	@patch(
		"propms.property_management_solution.doctype.lease.lease.is_automatic_lease_expiry_enabled",
		return_value=False,
	)
	def test_save_does_not_expire_when_disabled(self, _flag):
		from propms.property_management_solution.doctype.lease.lease import Lease

		lease = Lease.__new__(Lease)
		lease.lease_status = "Active"
		lease.start_date = "2020-01-01"
		lease.end_date = "2020-12-31"
		lease.skip_end_date = 0
		lease.set_lease_status()
		self.assertEqual(lease.lease_status, "Active")

	@patch(
		"propms.property_management_solution.doctype.lease.lease.is_automatic_lease_expiry_enabled",
		return_value=True,
	)
	def test_save_expires_when_enabled(self, _flag):
		from propms.property_management_solution.doctype.lease.lease import Lease

		lease = Lease.__new__(Lease)
		lease.lease_status = "Active"
		lease.start_date = "2020-01-01"
		lease.end_date = "2020-12-31"
		lease.skip_end_date = 0
		lease.set_lease_status()
		self.assertEqual(lease.lease_status, "Expired")

	@patch("propms.property_management_solution.doctype.lease.lease.frappe.db.commit")
	@patch("propms.property_management_solution.doctype.lease.lease.frappe.db.set_value")
	@patch("propms.property_management_solution.doctype.lease.lease.frappe.get_all")
	@patch(
		"propms.property_management_solution.doctype.lease.lease.is_automatic_lease_expiry_enabled",
		return_value=False,
	)
	def test_daily_scheduler_skips_expiry_when_disabled(self, _flag, get_all, set_value, _commit):
		from propms.property_management_solution.doctype.lease.lease import update_lease_statuses

		get_all.return_value = [
			_dict(
				name="LEASE-001",
				lease_status="Active",
				start_date="2020-01-01",
				end_date="2020-12-31",
				skip_end_date=0,
			)
		]
		update_lease_statuses()
		set_value.assert_not_called()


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
		self.invoices.append(_dict(name=name, lease=lease, from_date="2026-11-01", to_date="2026-11-30"))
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
