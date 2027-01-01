import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from propms import lease_invoice as billing
from propms import lease_invoice_schedule as scheduling


def item(amount, valid_from=None):
	return SimpleNamespace(
		lease_item="Rent",
		amount=amount,
		valid_from=valid_from,
		frequency="Monthly",
		paid_by="Tenant",
		currency_code="TZS",
		witholding_tax=0,
		invoice_item_group="1",
		document_type="Sales Invoice",
	)


def row(name, period, rate, invoice=None, order=None, due=None):
	return SimpleNamespace(
		name=name,
		parent="L1",
		lease_item="Rent",
		schedule_start_date=period,
		date_to_invoice=due or period,
		rate=rate,
		invoice_number=invoice,
		sales_order_number=order,
	)


class TestScheduleRates(unittest.TestCase):
	def setUp(self):
		self.lease = MagicMock()
		self.lease.name = "L1"
		self.lease.start_date = date(2026, 12, 1)
		self.lease.end_date = date(2027, 1, 31)
		self.lease.days_to_invoice_in_advance = 0
		self.lease.lease_item = [item(100), item(110, date(2027, 1, 1))]
		self.rows = []
		self.writes = []

	def run_schedule(self, enabled=True):
		settings = {"make_invoice_schedule_up_to_tomorrow_only": 1, "invoice_start_date": date(2026, 12, 1)}
		with (
			patch.object(scheduling, "frappe") as frappe,
			patch.object(scheduling, "_lock_lease"),
			patch.object(scheduling, "_cleanup_post_end_schedules"),
			patch.object(scheduling, "today", return_value="2026-12-22"),
			patch.object(scheduling, "makeInvoiceSchedule", side_effect=self.create_row),
			patch.object(scheduling, "app_error_log") as error,
		):
			frappe.get_single.return_value = SimpleNamespace(get=settings.get, use_valid_from_date=enabled)
			frappe.qb.from_.return_value.select.return_value.where.return_value.run.return_value = [("L1",)]
			frappe.get_doc.return_value = self.lease
			frappe.get_all.side_effect = lambda doctype, filters, fields: [
				r
				for r in self.rows
				if "date_to_invoice" not in filters or r.date_to_invoice >= filters["date_to_invoice"][1]
			]
			frappe.db.exists.side_effect = lambda doctype, filters: any(
				all(getattr(r, k) == v for k, v in filters.items()) for r in self.rows
			)
			frappe.db.set_value.side_effect = self.update_row
			scheduling.make_lease_invoice_schedule()
			error.assert_not_called()

	def create_row(self, period, code, customer, label, lease, qty, rate, *args):
		# Shared production creator skips zero-rate items.
		if rate:
			new = row(str(len(self.rows)), period, rate)
			self.rows.append(new)
			self.writes.append(("insert", new.name))

	def update_row(self, doctype, name, field, value):
		self.assertEqual(field, "rate")
		for r in self.rows:
			if r.name == name:
				r.rate = value
				self.writes.append(("update", name))
				return
		self.fail("Unknown schedule")

	def assert_current(self, *rows):
		with patch.object(billing, "frappe") as frappe:
			frappe.db.get_single_value.return_value = 1
			def throw(message):
				raise ValueError(message)

			frappe.throw.side_effect = throw
			billing._assert_schedule_rates_current(self.lease, rows)

	def test_new_period_rates_and_repeat(self):
		self.run_schedule()
		self.assertEqual(
			[(r.schedule_start_date, r.rate) for r in self.rows],
			[(date(2026, 12, 1), 100), (date(2027, 1, 1), 110)],
		)
		self.assert_current(*self.rows)
		self.writes.clear()
		self.run_schedule()
		self.assertEqual(self.writes, [])

	def test_existing_unbilled_reconciled_but_links_preserved(self):
		jan = date(2027, 1, 1)
		self.rows = [
			row("D", date(2026, 12, 1), 100),
			row("J", jan, 100),
			row("SI", jan, 100, invoice="INV"),
			row("SO", jan, 100, order="ORD"),
		]
		self.run_schedule()
		self.assertEqual([r.rate for r in self.rows], [100, 110, 100, 100])
		self.assert_current(*self.rows[:2])
		self.assertEqual(self.writes, [("update", "J")])

	def test_zero_then_positive(self):
		self.lease.lease_item[1].amount = 0
		self.rows = [row("D", date(2026, 12, 1), 100), row("J", date(2027, 1, 1), 100)]
		self.run_schedule()
		self.assertEqual(self.rows[1].rate, 0)
		self.lease.lease_item[1].amount = 125
		self.run_schedule()
		self.assertEqual(self.rows[1].rate, 125)

	def test_no_effective_item_leaves_existing_row(self):
		self.lease.lease_item = [item(110, date(2027, 1, 1))]
		dec = row("D", date(2026, 12, 1), 100)
		self.rows = [dec]
		self.run_schedule()
		self.assertEqual(dec.rate, 100)
		with self.assertRaisesRegex(ValueError, "No effective Lease Item"):
			self.assert_current(dec)

	def test_disabled_setting_preserves_previous_behavior(self):
		self.rows = [row("D", date(2026, 12, 1), 100)]
		self.run_schedule(False)
		self.assertEqual([r.rate for r in self.rows], [100, 100])
		self.assertEqual(self.writes, [("insert", "1")])

	def test_equal_effective_dates_keep_child_order_and_cutoff(self):
		self.lease.lease_item.append(item(140, date(2027, 1, 1)))
		self.rows = [
			row("old", date(2026, 12, 1), 90, due=date(2026, 11, 25)),
			row("J", date(2027, 1, 1), 100),
		]
		self.run_schedule()
		self.assertEqual([r.rate for r in self.rows], [90, 110])
		self.assert_current(self.rows[1])
