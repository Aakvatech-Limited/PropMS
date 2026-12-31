# Copyright (c) 2026, Aakvatech and Contributors
# See license.txt

import unittest
from datetime import date

from frappe import _dict

from propms.lease_invoice import get_group_skip_reason, group_schedule_rows


def make_row(name, parent, lease_item="Rent", paid_by="Tenant", day=1, group="1", currency="EUR"):
	return _dict(
		name=name,
		parent=parent,
		lease_item=lease_item,
		paid_by=paid_by,
		invoice_item_group=group,
		date_to_invoice=date(2026, 11, day),
		currency=currency,
	)


class TestGroupScheduleRows(unittest.TestCase):
	def test_rows_of_one_lease_and_date_share_an_invoice(self):
		rows = [make_row("LIS1", "MV-1"), make_row("LIS2", "MV-1", lease_item="Service Charge")]
		self.assertEqual([[r.name for r in g] for g in group_schedule_rows(rows)], [["LIS1", "LIS2"]])

	def test_each_key_field_starts_a_new_invoice(self):
		rows = [
			make_row("LIS1", "MV-1"),
			make_row("LIS2", "MV-1", paid_by="Other Tenant"),
			make_row("LIS3", "MV-1", paid_by="Other Tenant", group="2"),
			make_row("LIS4", "MV-1", paid_by="Other Tenant", group="2", day=15),
			make_row("LIS5", "MV-1", paid_by="Other Tenant", group="2", day=15, currency="USD"),
			make_row("LIS6", "MV-2", paid_by="Other Tenant", group="2", day=15, currency="USD"),
		]
		self.assertEqual(
			[[r.name for r in g] for g in group_schedule_rows(rows)],
			[["LIS1"], ["LIS2"], ["LIS3"], ["LIS4"], ["LIS5"], ["LIS6"]],
		)

	def test_no_rows_give_no_groups(self):
		self.assertEqual(group_schedule_rows([]), [])


class TestGroupSkipReason(unittest.TestCase):
	def test_complete_group_is_billed(self):
		rows = [make_row("LIS1", "MV-1"), make_row("LIS2", "MV-1")]
		self.assertIsNone(get_group_skip_reason(rows, {"MV-1"}))

	def test_row_without_lease_item_skips_the_whole_group(self):
		"""One row without item used to abort the run for every lease."""
		rows = [make_row("LIS1", "MV-1"), make_row("LIS2", "MV-1", lease_item=None)]
		reason = get_group_skip_reason(rows, {"MV-1"})
		self.assertIn("LIS2", reason)
		self.assertNotIn("LIS1", reason)

	def test_rows_of_a_missing_lease_are_skipped(self):
		"""Orphaned schedule rows, for example left behind by a renamed lease."""
		reason = get_group_skip_reason([make_row("LIS1", "E-1")], {"MV-1"})
		self.assertIn("E-1", reason)

	def test_bad_group_does_not_affect_other_groups(self):
		rows = [make_row("LIS1", "E-1", lease_item=None), make_row("LIS2", "MV-1")]
		reasons = [get_group_skip_reason(g, {"MV-1"}) for g in group_schedule_rows(rows)]
		self.assertIsNotNone(reasons[0])
		self.assertIsNone(reasons[1])


class TestLeaseWithholdingRates(unittest.TestCase):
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

	def test_persist_corrects_insert_time_default(self):
		from types import SimpleNamespace
		from unittest.mock import Mock

		from propms.lease_invoice import _apply_lease_withholding_rates

		meta = Mock()
		meta.has_field.return_value = True
		row = SimpleNamespace(meta=meta, withholding_tax_rate=15, db_set=Mock())
		row.get = lambda field: getattr(row, field)
		_apply_lease_withholding_rates(
			SimpleNamespace(items=[row]), [{"withholding_tax_rate": 0}], persist=True
		)
		row.db_set.assert_called_once_with("withholding_tax_rate", 0, update_modified=False)
		self.assertEqual(row.withholding_tax_rate, 0)

	def test_make_invoice_restores_wht_for_sales_invoice_and_order(self):
		from types import SimpleNamespace
		from unittest.mock import MagicMock, Mock, patch

		from propms import lease_invoice as billing

		for doctype in ("Sales Invoice", "Sales Order"):
			with self.subTest(doctype=doctype):
				start = date(2026, 12, 1)
				meta = Mock()
				meta.has_field.return_value = True
				row = SimpleNamespace(meta=meta, withholding_tax_rate=15, db_set=Mock())
				row.get = lambda field: getattr(row, field)
				doc = MagicMock(
					doctype=doctype, items=[row], from_date=start, to_date=start, due_date=start
				)
				doc.calculate_taxes_and_totals.side_effect = lambda: setattr(
					row, "withholding_tax_rate", 15
				)
				doc.insert.side_effect = lambda: setattr(row, "withholding_tax_rate", 15)
				items = [{"item_code": "Rent", "qty": 1, "rate": 100, "withholding_tax_rate": 0}]
				with (
					patch.object(billing, "frappe") as frappe,
					patch.object(billing, "_lock_lease"),
					patch.object(billing, "_existing_invoice", return_value=None),
					patch.object(billing, "_assert_no_period_overlap"),
					patch.object(billing, "getDueDate", return_value=start),
					patch.object(billing, "getCostCenter", return_value=None),
					patch.object(billing, "getTax"),
					patch.object(billing, "today", return_value=str(start)),
				):
					frappe.parse_json.return_value = items
					frappe.get_doc.return_value = doc
					frappe.get_value.return_value = "Test"
					frappe.db.get_single_value.return_value = True
					result = billing.makeInvoice(
						start, "Customer", items, "TZS", "Lease", "Rent", 1, start, doctype
					)
				self.assertIs(result, doc)
				self.assertEqual(row.withholding_tax_rate, 0)
				row.db_set.assert_called_once_with("withholding_tax_rate", 0, update_modified=False)
				doc.submit.assert_called_once()
