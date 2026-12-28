import unittest
from types import SimpleNamespace
from unittest.mock import patch

from propms import lease_schedule_cleanup as cleanup


def row(name, invoice=None, order=None):
	return SimpleNamespace(name=name, invoice_number=invoice, sales_order_number=order)


class TestScheduleCleanup(unittest.TestCase):
	def test_snapshot_links_prevent_deletion(self):
		with patch.object(cleanup, "frappe") as frappe, patch.object(cleanup, "_lock_lease") as lock:
			for candidate in (row("draft", invoice="SI-D"), row("submitted", invoice="SI-S"), row("so", order="SO")):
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
