import json
from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_months, get_first_day, nowdate

from propms.lease_invoice import (
	getCostCenter,
	getDueDate,
	getTax,
	leaseInvoiceAutoCreate,
	makeInvoice,
)
from propms.property_management_solution.doctype.lease.lease import (
	make_lease_invoice_schedule as build_schedule_for_lease,
)
from propms.tests.utils import create_customer, create_item, create_lease, set_settings


class TestLeaseInvoiceTaxes(TestCase):
	def test_template_reload_does_not_duplicate_taxes(self):
		invoice = frappe.get_doc({"doctype": "Sales Invoice", "taxes_and_charges": "Standard"})
		tax = {"charge_type": "On Net Total", "account_head": "Output VAT", "rate": 18}
		invoice.append("taxes", tax.copy())
		with patch("propms.lease_invoice.get_taxes_and_charges", return_value=[tax]):
			getTax(invoice)
			getTax(invoice)
		self.assertEqual(len(invoice.taxes), 1)
		self.assertEqual(invoice.taxes[0].rate, 18)

	def test_template_reload_replaces_stale_taxes_and_preserves_template_rows(self):
		invoice = frappe.get_doc({"doctype": "Sales Invoice", "taxes_and_charges": "Replacement"})
		invoice.append("taxes", {"account_head": "Old VAT", "rate": 0})
		taxes = [
			{"charge_type": "On Net Total", "account_head": "Output VAT", "rate": 18},
			{"charge_type": "On Net Total", "account_head": "Levy", "rate": 1},
		]
		with patch("propms.lease_invoice.get_taxes_and_charges", return_value=taxes):
			getTax(invoice)
		self.assertEqual([row.account_head for row in invoice.taxes], ["Output VAT", "Levy"])
		self.assertEqual([row.idx for row in invoice.taxes], [1, 2])


	def test_blank_and_explicit_item_tax_resolution(self):
		from propms.lease_tax import resolve_item_tax_template
		with patch("propms.lease_tax.get_item_tax_template", return_value=None), patch(
			"propms.lease_tax.frappe.get_meta"
		) as meta:
			meta.return_value.has_field.return_value = False
			self.assertIsNone(resolve_item_tax_template("_Test Item", "_Test Company", nowdate()))
		with patch("propms.lease_tax.get_item_tax_template", return_value="Company Item Tax"), patch(
			"propms.lease_tax.validate_company_tax_template"
		) as validate:
			self.assertEqual(
				resolve_item_tax_template("_Test Item", "_Test Company", nowdate()),
				"Company Item Tax",
			)
			validate.assert_called_once_with("Item Tax Template", "Company Item Tax", "_Test Company")

	def test_explicit_item_tax_template_takes_precedence(self):
		from propms.lease_tax import resolve_item_tax_template
		with patch("propms.lease_tax.get_item_tax_template") as native, patch(
			"propms.lease_tax.validate_company_tax_template"
		):
			self.assertEqual(
				resolve_item_tax_template("_Test Item", "_Test Company", nowdate(), explicit="Chosen Tax"),
				"Chosen Tax",
			)
			native.assert_not_called()

	def test_company_tax_template_rejects_mismatch(self):
		from propms.lease_tax import validate_company_tax_template
		with patch("propms.lease_tax.frappe.db.get_value", return_value=frappe._dict(company="Other", disabled=0)):
			with self.assertRaises(frappe.ValidationError):
				validate_company_tax_template("Item Tax Template", "Wrong Company", "_Test Company")



class TestLeaseInvoice(IntegrationTestCase):
	def setUp(self):
		set_settings(
			invoice_start_date=add_months(nowdate(), -1),
			auto_submit_sales_invoice=0,
			auto_submit_sales_order=0,
		)

	def test_get_cost_center_from_lease(self):
		lease = create_lease("_Test Cost Centre Property")
		self.assertEqual(
			getCostCenter(lease.name),
			frappe.db.get_value("Property", lease.property, "cost_center"),
		)

	def test_get_due_date(self):
		self.assertTrue(getDueDate(nowdate(), create_customer()))

	def test_make_invoice_creates_draft_sales_invoice(self):
		lease = create_lease("_Test Invoice Property")
		items = json.dumps([{"item_code": create_item(), "qty": 1, "rate": 1000}])
		invoice = makeInvoice(
			nowdate(),
			lease.customer,
			items,
			frappe.db.get_value("Lease", lease.name, "security_deposit_currency"),
			lease.name,
			create_item(),
			1.0,
			get_first_day(nowdate()),
		)
		self.assertIsNotNone(invoice, "makeInvoice swallowed an exception and returned None")
		self.assertEqual(invoice.doctype, "Sales Invoice")
		self.assertEqual(invoice.docstatus, 0)


	def test_generated_sales_invoice_persists_explicit_withholding(self):
		if not frappe.get_meta("Sales Invoice Item").has_field("withholding_tax_rate"):
			self.skipTest("Optional withholding field is not installed")
		for rate in (0, 10):
			with self.subTest(rate=rate):
				lease = create_lease(f"_Test WHT Invoice {rate}")
				item_code = create_item()
				items = json.dumps([{
					"item_code": item_code, "qty": 1, "rate": 1000,
					"withholding_tax_rate": rate,
				}])
				invoice = makeInvoice(
					nowdate(), lease.customer, items, lease.security_deposit_currency,
					lease.name, item_code, 1.0, get_first_day(nowdate()),
				)
				self.assertEqual(invoice.reload().items[0].withholding_tax_rate, rate)

	def test_make_invoice_without_customer_is_reported(self):
		lease = create_lease("_Test No Customer Property")
		items = json.dumps([{"item_code": create_item(), "qty": 1, "rate": 1000}])
		with self.assertRaises(frappe.ValidationError):
			makeInvoice(nowdate(), None, items, "TZS", lease.name, create_item(), 1.0, nowdate())

	def test_auto_create_handles_empty_schedule(self):
		"""An empty schedule must not raise; the last-group flush has nothing to flush."""
		frappe.db.delete("Lease Invoice Schedule")
		leaseInvoiceAutoCreate()

	def test_auto_create_stamps_invoice_number_on_schedule(self):
		frappe.db.delete("Lease Invoice Schedule")
		lease = create_lease("_Test Auto Invoice Property", end_date=add_months(nowdate(), 3))
		build_schedule_for_lease(lease.name)
		frappe.db.set_value(
			"Lease Invoice Schedule",
			{"parent": lease.name},
			"date_to_invoice",
			nowdate(),
			update_modified=False,
		)
		leaseInvoiceAutoCreate()
		stamped = frappe.get_all(
			"Lease Invoice Schedule",
			filters={"parent": lease.name, "invoice_number": ("is", "set")},
			pluck="invoice_number",
		)
		self.assertTrue(stamped, "no Sales Invoice was linked back to the schedule")


class TestMissingLeaseItem(TestCase):
	def test_missing_item_rejects_entire_schedule_group(self):
		from propms.lease_invoice import _create_schedule_group

		rows = [
			frappe._dict(name="valid-row", lease_item="Rent"),
			frappe._dict(name="blank-row", lease_item=None),
		]
		for row in rows:
			row.invoice_number = None
			row.sales_order_number = None
		lease = frappe._dict(docstatus=1, lease_status="Active")
		with (
			patch("propms.lease_invoice._lock_lease"),
			patch("propms.lease_invoice.frappe.get_doc", side_effect=[*rows, lease]),
			patch("propms.lease_invoice._assert_schedule_rates_current") as validate_rates,
			patch("propms.lease_invoice.makeInvoice") as make_invoice,
		):
			with self.assertRaisesRegex(frappe.ValidationError, "Lease-1.*missing Lease Item: blank-row"):
				_create_schedule_group("Lease-1", ["valid-row", "blank-row"])
			validate_rates.assert_not_called()
			make_invoice.assert_not_called()



class TestLeaseServicePeriod(TestCase):
	def setUp(self):
		self.lease = frappe._dict(name="Lease-1", start_date="2026-01-01", end_date="2026-12-31")
		self.schedule = frappe._dict(
			name="LIS-1", schedule_start_date="2026-01-01", date_to_invoice="2025-12-15", qty=1,
			lease_item="Rent", rate=100,
		)

	def test_advance_invoice_uses_service_dates(self):
		from propms.lease_invoice import _schedule_service_period
		from frappe.utils import getdate

		self.assertEqual(
			_schedule_service_period(self.lease, self.schedule),
			(getdate("2026-01-01"), getdate("2026-01-31")),
		)

	def test_service_dates_outside_lease_are_rejected(self):
		from propms.lease_invoice import _schedule_service_period

		for start, qty in (("2025-12-01", 1), ("2026-12-01", 2), ("2027-01-01", 1)):
			with self.subTest(start=start, qty=qty):
				self.schedule.schedule_start_date = start
				self.schedule.qty = qty
				with self.assertRaisesRegex(frappe.ValidationError, "outside Lease"):
					_schedule_service_period(self.lease, self.schedule)

	def test_effective_date_inside_service_period_is_rejected(self):
		from propms.lease_invoice import _assert_schedule_rates_current

		self.lease.lease_item = [
			frappe._dict(lease_item="Rent", valid_from="2026-01-01", amount=100),
			frappe._dict(lease_item="Rent", valid_from="2026-01-15", amount=200),
		]
		with patch("propms.lease_invoice.frappe.db.get_single_value", return_value=1):
			with self.assertRaisesRegex(frappe.ValidationError, "crosses a Lease Item effective date"):
				_assert_schedule_rates_current(self.lease, [self.schedule])

	def test_effective_date_at_period_start_is_allowed(self):
		from propms.lease_invoice import _assert_schedule_rates_current

		self.lease.lease_item = [
			frappe._dict(lease_item="Rent", valid_from="2026-01-01", amount=100),
			frappe._dict(lease_item="Rent", valid_from="2026-02-01", amount=200),
		]
		with patch("propms.lease_invoice.frappe.db.get_single_value", return_value=1):
			_assert_schedule_rates_current(self.lease, [self.schedule])
			self.schedule.schedule_start_date = "2026-02-01"
			self.schedule.rate = 200
			_assert_schedule_rates_current(self.lease, [self.schedule])


class TestLeaseWithholdingRates(TestCase):
	def test_explicit_zero_and_nonzero_override_item_defaults(self):
		from types import SimpleNamespace
		from unittest.mock import Mock

		from propms.lease_invoice import _apply_lease_withholding_rates

		for rate in (0, 5, 10):
			with self.subTest(rate=rate):
				meta = Mock()
				meta.has_field.return_value = True
				row = SimpleNamespace(meta=meta, withholding_tax_rate=15)
				_apply_lease_withholding_rates(
					SimpleNamespace(items=[row]), [{"withholding_tax_rate": rate}]
				)
				self.assertEqual(row.withholding_tax_rate, rate)

	def test_optional_field_absent_is_ignored(self):
		from types import SimpleNamespace
		from unittest.mock import Mock

		from propms.lease_invoice import _apply_lease_withholding_rates

		meta = Mock()
		meta.has_field.return_value = False
		row = SimpleNamespace(meta=meta)
		_apply_lease_withholding_rates(
			SimpleNamespace(items=[row]), [{"withholding_tax_rate": 10}]
		)
		self.assertFalse(hasattr(row, "withholding_tax_rate"))

	def test_unspecified_rate_preserves_default(self):
		from types import SimpleNamespace
		from unittest.mock import Mock

		from propms.lease_invoice import _apply_lease_withholding_rates

		meta = Mock()
		meta.has_field.return_value = True
		row = SimpleNamespace(meta=meta, withholding_tax_rate=10)
		for source in ({}, {"withholding_tax_rate": None}):
			_apply_lease_withholding_rates(SimpleNamespace(items=[row]), [source])
			self.assertEqual(row.withholding_tax_rate, 10)


class TestSharedBillingPeriods(TestCase):
	def test_mid_month_period_and_finite_partial_month(self):
		from datetime import date
		from propms.lease_billing_period import billing_period, service_period

		start = date(2026, 7, 15)
		end, qty = billing_period(start, 1)
		self.assertEqual((end, qty), (date(2026, 8, 14), 1.0))
		lease = frappe._dict(name="TEST-LEASE", start_date=start, end_date=date(2026, 7, 25))
		end, qty = billing_period(start, 1, lease.end_date)
		self.assertEqual(end, lease.end_date)
		self.assertAlmostEqual(qty, 11 / 31)
		self.assertEqual(service_period(lease, start, qty), (start, end))

	def test_open_ended_lease_uses_complete_period(self):
		from datetime import date
		from propms.lease_billing_period import billing_period, contractual_end, service_period

		start = date(2026, 7, 15)
		lease = frappe._dict(name="TEST-LEASE", start_date=start, end_date=None, skip_end_date=1)
		self.assertIsNone(contractual_end(lease))
		end, qty = billing_period(start, 3, contractual_end(lease))
		self.assertEqual((end, qty), (date(2026, 10, 14), 3.0))
		self.assertEqual(service_period(lease, start, qty), (start, end))

	def test_skip_flag_does_not_override_populated_end_date(self):
		from datetime import date
		from propms.lease_billing_period import contractual_end

		lease = frappe._dict(name="TEST-LEASE", end_date=date(2026, 7, 25), skip_end_date=1)
		self.assertEqual(contractual_end(lease), lease.end_date)


class TestLeaseStatusEndDate(TestCase):
	def test_status_with_contractual_and_open_ended_dates(self):
		from datetime import date

		from propms.property_management_solution.doctype.lease.lease import get_status_for_lease

		today = date(2026, 7, 15)
		start = date(2026, 7, 1)
		for start_date, end_date, skip, expected in (
			(date(2026, 8, 1), date(2026, 9, 1), 0, "Upcoming"),
			(start, date(2026, 8, 1), 0, "Active"),
			(start, today, 0, "Active"),
			(start, date(2026, 7, 14), 0, "Expired"),
			(start, date(2026, 7, 14), 1, "Active"),
			(start, None, 1, "Active"),
			(start, None, 0, "Active"),
		):
			with self.subTest(start=start_date, end=end_date, skip=skip):
				lease = frappe._dict(start_date=start_date, end_date=end_date, skip_end_date=skip)
				self.assertEqual(get_status_for_lease(lease, today), expected)
