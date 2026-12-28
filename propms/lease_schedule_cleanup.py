import frappe

from propms.lease_invoice import _lock_lease


def delete_unbilled_schedule(lease_name, row):
	"""Keep invoice/order links intact, including links set after the candidate query."""
	if row.invoice_number or row.sales_order_number:
		return

	# Use the same lease lock as invoice creation, then read current link values.
	_lock_lease(lease_name)
	current = frappe.db.get_value(
		"Lease Invoice Schedule",
		{"name": row.name, "parent": lease_name},
		["invoice_number", "sales_order_number"],
		as_dict=True,
		for_update=True,
	)
	if current is not None and not (current.invoice_number or current.sales_order_number):
		frappe.delete_doc("Lease Invoice Schedule", row.name)
