import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import call, patch

from propms import lease_schedule_cleanup as cleanup


def row(name, invoice=None, order=None):
	return SimpleNamespace(name=name, invoice_number=invoice, sales_order_number=order)


class TestScheduleCleanup(unittest.TestCase):
	def test_snapshot_links_prevent_deletion(self):
		with patch.object(cleanup, "frappe") as frappe, patch.object(cleanup, "_lock_lease") as lock:
			for candidate in (
				row("draft", invoice="SI-D"),
				row("submitted", invoice="SI-S"),
				row("so", order="SO"),
			):
				cleanup.delete_unbilled_schedule("L1", candidate)
			lock.assert_not_called()
			frappe.db.get_value.assert_not_called()
			frappe.delete_doc.assert_not_called()

	def test_fresh_links_prevent_deletion(self):
		with patch.object(cleanup, "frappe") as frappe, patch.object(cleanup, "_lock_lease"):
			for current in (row("r", invoice="SI"), row("r", order="SO")):
				frappe.db.get_value.return_value = current
				cleanup.delete_unbilled_schedule("L1", row("r"))
			frappe.delete_doc.assert_not_called()

	def test_unlinked_row_deleted_after_lease_lock(self):
		with patch.object(cleanup, "frappe") as frappe, patch.object(cleanup, "_lock_lease") as lock:

			def read(*args, **kwargs):
				lock.assert_called_once_with("L1")
				return row("r")

			frappe.db.get_value.side_effect = read
			cleanup.delete_unbilled_schedule("L1", row("r"))
			frappe.db.get_value.assert_called_once_with(
				"Lease Invoice Schedule",
				{"name": "r", "parent": "L1"},
				["invoice_number", "sales_order_number"],
				as_dict=True,
				for_update=True,
			)
			frappe.delete_doc.assert_called_once_with("Lease Invoice Schedule", "r")

	def test_missing_or_moved_row_not_deleted(self):
		with patch.object(cleanup, "frappe") as frappe, patch.object(cleanup, "_lock_lease"):
			frappe.db.get_value.return_value = None
			cleanup.delete_unbilled_schedule("L1", row("r"))
			frappe.delete_doc.assert_not_called()


class TestScheduleCleanupRoutes(unittest.TestCase):
	def candidates(self, prefix):
		rows = [row(prefix + "-SI", invoice="SI"), row(prefix + "-SO", order="SO"), row(prefix + "-open")]
		for candidate in rows:
			candidate.lease_item = "Removed"
		return rows

	def test_nightly_cleanup_preserves_links(self):
		from propms import lease_invoice_schedule as scheduling

		rows = self.candidates("night")
		lease = SimpleNamespace(
			name="L1", start_date=date(2026, 12, 1), end_date=date(2027, 1, 31), lease_item=[]
		)
		settings = {"make_invoice_schedule_up_to_tomorrow_only": 1, "invoice_start_date": date(2026, 12, 1)}
		with (
			patch.object(scheduling, "frappe") as frappe,
			patch.object(scheduling, "today", return_value="2026-12-28"),
			patch.object(scheduling, "_cleanup_post_end_schedules"),
			patch.object(scheduling, "app_error_log") as error,
			patch.object(cleanup, "frappe", frappe),
			patch.object(cleanup, "_lock_lease"),
		):
			frappe.get_single.return_value = SimpleNamespace(get=settings.get, use_valid_from_date=0)
			frappe.qb.from_.return_value.select.return_value.where.return_value.run.return_value = [("L1",)]
			frappe.get_doc.return_value = lease
			frappe.get_all.return_value = rows
			frappe.db.get_value.return_value = rows[-1]
			scheduling.make_lease_invoice_schedule()
			frappe.delete_doc.assert_called_once_with("Lease Invoice Schedule", "night-open")
			error.assert_not_called()

	def test_manual_cleanup_preserves_links_in_all_three_paths(self):
		from propms.property_management_solution.doctype.lease import lease as manual

		groups = [self.candidates(prefix) for prefix in ("after-end", "before-start", "removed")]
		lease = SimpleNamespace(
			name="L1",
			start_date=date(2026, 12, 1),
			end_date=date(2027, 1, 31),
			lease_item=[SimpleNamespace(lease_item="Rent", frequency=None)],
		)
		with (
			patch.object(manual, "frappe") as frappe,
			patch.object(manual, "today", return_value="2026-12-28"),
			patch.object(manual, "app_error_log") as error,
			patch.object(cleanup, "frappe", frappe),
			patch.object(cleanup, "_lock_lease"),
		):
			frappe.get_doc.return_value = lease
			frappe.get_list.side_effect = [*groups, [{"lease_item": "Rent"}]]
			frappe.get_all.return_value = []
			frappe.db.get_single_value.return_value = date(2026, 12, 1)
			frappe.db.get_value.side_effect = [group[-1] for group in groups]
			manual.make_lease_invoice_schedule("L1")
			self.assertEqual(
				frappe.delete_doc.call_args_list,
				[call("Lease Invoice Schedule", group[-1].name) for group in groups],
			)
			error.assert_not_called()


class TestPostContractCleanup(unittest.TestCase):
	def test_all_statuses_and_fresh_dates_and_links(self):
		from propms import lease_invoice_schedule as scheduling

		contract = SimpleNamespace(end_date=date(2026, 12, 31), skip_end_date=0)
		open_ended = SimpleNamespace(end_date=date(2026, 12, 31), skip_end_date=1)
		candidates = [
			SimpleNamespace(name="after", schedule_start_date="2027-01-01", date_to_invoice="2026-12-15"),
			SimpleNamespace(
				name="historical", schedule_start_date="2026-12-31", date_to_invoice="2027-01-01"
			),
			SimpleNamespace(name="fallback", schedule_start_date=None, date_to_invoice="2027-01-01"),
		]
		fresh_after = SimpleNamespace(**vars(candidates[0]), invoice_number=None, sales_order_number=None)
		fresh_linked = SimpleNamespace(**vars(candidates[2]), invoice_number="SI", sales_order_number=None)
		with (
			patch.object(scheduling, "frappe") as frappe,
			patch.object(scheduling, "_lock_lease"),
			patch.object(scheduling, "delete_unbilled_schedule") as delete,
			patch.object(scheduling, "app_error_log") as error,
		):
			frappe.get_all.side_effect = [["ACTIVE", "EXPIRED", "OPEN"], candidates, candidates]
			frappe.db.get_value.side_effect = [
				contract,
				fresh_after,
				fresh_linked,
				contract,
				fresh_after,
				fresh_linked,
				open_ended,
			]
			scheduling._cleanup_post_end_schedules()
			self.assertEqual(
				delete.call_args_list,
				[
					call("ACTIVE", fresh_after),
					call("ACTIVE", fresh_linked),
					call("EXPIRED", fresh_after),
					call("EXPIRED", fresh_linked),
				],
			)
			error.assert_not_called()
			frappe.get_all.assert_any_call("Lease", filters={"end_date": ["is", "set"]}, pluck="name")
