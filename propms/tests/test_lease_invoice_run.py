import unittest
from types import SimpleNamespace
from unittest.mock import patch

from propms import lease_invoice as invoicing


class TestLeaseInvoiceRun(unittest.TestCase):
	def test_enqueue_uses_explicit_two_hour_timeout(self):
		with patch.object(invoicing, "frappe") as frappe:
			invoicing.enqueue_lease_invoice_auto_create()
			frappe.enqueue.assert_called_once_with(
				"propms.lease_invoice.leaseInvoiceAutoCreate", queue="long", timeout=7200, now=False
			)

	def test_status_guard_and_activation_retry(self):
		row = SimpleNamespace(
			name="ROW",
			invoice_number=None,
			sales_order_number=None,
			schedule_start_date="2027-01-01",
			date_to_invoice="2027-01-01",
			lease_item="Rent",
			qty=1,
			rate=100,
			tax=0,
			paid_by="Tenant",
			currency="TZS",
			document_type="Sales Invoice",
		)
		lease = SimpleNamespace(docstatus=0, lease_status="Draft", end_date=None, company="Company")
		invoice = SimpleNamespace(name="SI-1", doctype="Sales Invoice")

		with (
			patch.object(invoicing, "frappe") as frappe,
			patch.object(invoicing, "_", side_effect=lambda message: message),
			patch.object(invoicing, "_lock_lease"),
			patch.object(invoicing, "get_group_skip_reason", return_value=None),
			patch.object(invoicing, "_assert_schedule_rates_current") as rates,
			patch.object(invoicing, "getCostCenter", return_value="Cost Center"),
			patch.object(invoicing, "add_months", return_value="2027-02-01"),
			patch.object(invoicing, "add_days", return_value="2027-01-31"),
			patch.object(invoicing, "makeInvoice", return_value=invoice) as make_invoice,
		):
			frappe.get_doc.side_effect = lambda doctype, name: lease if doctype == "Lease" else row
			frappe.db.exists.return_value = True
			frappe.get_cached_doc.return_value = SimpleNamespace(enable_deferred_revenue=0)
			frappe.throw.side_effect = ValueError

			for status in ("Draft", "Not Materialized", "Closed", "Terminated"):
				with self.subTest(status=status):
					lease.lease_status = status
					with self.assertRaises(ValueError):
						invoicing._create_schedule_group("LEASE", ["ROW"])
			lease.lease_status = "Active"
			lease.docstatus = 2
			with self.assertRaises(ValueError):
				invoicing._create_schedule_group("LEASE", ["ROW"])
			make_invoice.assert_not_called()
			rates.assert_not_called()
			frappe.db.set_value.assert_not_called()

			lease.docstatus = 0
			for status in (
				"Active",
				"Upcoming",
				"Vacating",
				"Expired",
				"Renewal to Previous Lease",
				"Adendum to Previous Lease",
				"",
				None,
			):
				with self.subTest(status=status):
					lease.lease_status = status
					make_invoice.reset_mock()
					frappe.db.set_value.reset_mock()
					self.assertIs(invoicing._create_schedule_group("LEASE", ["ROW"]), invoice)
					make_invoice.assert_called_once()
					frappe.db.set_value.assert_called_once_with(
						"Lease Invoice Schedule", "ROW", "invoice_number", "SI-1"
					)

	def test_contract_end_uses_service_start_and_allows_open_ended(self):
		lease = SimpleNamespace(end_date="2026-12-31", skip_end_date=0)
		row = SimpleNamespace(schedule_start_date="2027-01-01", date_to_invoice="2026-12-15")
		self.assertTrue(invoicing._starts_after_contract_end(lease, row))
		row.schedule_start_date = "2026-12-31"
		row.date_to_invoice = "2027-01-01"
		self.assertFalse(invoicing._starts_after_contract_end(lease, row))
		row.schedule_start_date = None
		self.assertTrue(invoicing._starts_after_contract_end(lease, row))
		lease.skip_end_date = 1
		self.assertFalse(invoicing._starts_after_contract_end(lease, row))
		lease.skip_end_date = 0
		lease.end_date = None
		self.assertFalse(invoicing._starts_after_contract_end(lease, row))

	def test_post_contract_group_is_rejected_before_invoice(self):
		row = SimpleNamespace(
			name="ROW",
			invoice_number=None,
			sales_order_number=None,
			schedule_start_date="2027-01-01",
			date_to_invoice="2026-12-15",
		)
		lease = SimpleNamespace(docstatus=0, lease_status="Expired", end_date="2026-12-31", skip_end_date=0)
		with (
			patch.object(invoicing, "frappe") as frappe,
			patch.object(invoicing, "_", side_effect=lambda message: message),
			patch.object(invoicing, "_lock_lease"),
			patch.object(invoicing, "get_group_skip_reason", return_value=None),
			patch.object(invoicing, "_assert_schedule_rates_current") as rates,
			patch.object(invoicing, "makeInvoice") as make_invoice,
		):
			frappe.get_doc.side_effect = lambda doctype, name: lease if doctype == "Lease" else row
			frappe.db.exists.return_value = True
			frappe.throw.side_effect = ValueError
			with self.assertRaisesRegex(ValueError, "starts after the contractual end"):
				invoicing._create_schedule_group("LEASE", ["ROW"])
			rates.assert_not_called()
			make_invoice.assert_not_called()
			frappe.db.set_value.assert_not_called()

	def test_failed_group_does_not_stop_other_leases(self):
		rows = [
			SimpleNamespace(
				name=name,
				parent=lease,
				paid_by="Tenant",
				invoice_item_group="Rent",
				date_to_invoice="2027-01-01",
				currency="TZS",
				document_type="Sales Invoice",
			)
			for name, lease in (("ROW-1", "DRAFT"), ("ROW-2", "ACTIVE"))
		]
		with (
			patch.object(invoicing, "frappe") as frappe,
			patch.object(invoicing, "today", return_value="2027-01-01"),
			patch.object(invoicing, "app_error_log") as log,
			patch.object(
				invoicing,
				"_create_schedule_group",
				side_effect=[ValueError("Lease is Draft"), SimpleNamespace(name="SI-2")],
			),
		):
			frappe.db.get_single_value.return_value = "2027-01-01"
			frappe.get_all.return_value = rows
			result = invoicing.leaseInvoiceAutoCreate()
			self.assertEqual(result["generated"], ["SI-2"])
			self.assertEqual(result["failed"], [{"lease": "DRAFT", "schedules": ["ROW-1"]}])
			frappe.db.rollback.assert_called_once_with(save_point="lease_invoice_group")
			self.assertEqual(frappe.db.commit.call_count, 2)
			log.assert_called_once()
