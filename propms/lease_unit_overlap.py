"""Unit-aware candidate selection for the existing active lease limit."""

import frappe


def get_lease_billing_units(lease):
	"""Use the header property only for items without an explicit unit."""
	units = {item.property_unit or lease.property for item in lease.lease_item or []}
	if not units:
		units.add(lease.property)
	return {unit for unit in units if unit}


def get_unit_overlap_candidates(lease_name, unit, statuses):
	"""Find each other blocking lease once, whether its unit is explicit or inherited."""
	if not unit or not statuses:
		return []
	lease = frappe.qb.DocType("Lease")
	item = frappe.qb.DocType("Lease Item")
	query = (
		frappe.qb.from_(lease)
		.left_join(item)
		.on((item.parent == lease.name) & (item.parenttype == "Lease") & (item.parentfield == "lease_item"))
		.select(lease.name, lease.start_date, lease.end_date, lease.skip_end_date)
		.distinct()
		.where(lease.docstatus < 2)
		.where(lease.lease_status.isin(statuses))
		.where(
			(item.property_unit == unit)
			| ((item.property_unit.isnull() | (item.property_unit == "")) & (lease.property == unit))
		)
	)
	if lease_name:
		query = query.where(lease.name != lease_name)
	return query.run(as_dict=True)
