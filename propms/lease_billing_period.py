"""Shared service-period rules for lease scheduling and invoicing.

A populated contractual end date remains a hard billing bound even when a
legacy lease has Skip End Date checked. Only a genuinely open-ended lease
(with the flag set and no end date) has a rolling scheduling horizon.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, flt, getdate


def contractual_end(lease):
	if lease.end_date:
		return getdate(lease.end_date)
	if lease.get("skip_end_date"):
		return None
	frappe.throw(_("Lease {0} requires an end date or Skip End Date").format(lease.name))


def billing_period(start, frequency, end=None):
	"""Return the inclusive period end and monthly-rate quantity.

	Keep the established partial-month calculation on finite final periods.
	A scheduler's planning horizon is not a contractual end date.
	"""
	from propms.auto_custom import getDateMonthDiff

	start = getdate(start)
	period_end = getdate(add_days(add_months(start, frequency), -1))
	if end is not None and period_end > getdate(end):
		end = getdate(end)
		return end, flt(getDateMonthDiff(start, end, 1))
	return period_end, float(frequency)


def service_period(lease, start, quantity):
	"""Validate persisted billing quantities; never silently shorten an invoice."""
	start = getdate(start)
	quantity = flt(quantity)
	lease_start = getdate(lease.start_date) if lease.start_date else None
	end = contractual_end(lease)
	if quantity <= 0 or lease_start is None:
		frappe.throw(_("Lease {0} requires a start date and positive billing quantity").format(lease.name))
	if quantity != int(quantity):
		if end is None:
			frappe.throw(_("Open-ended Lease {0} cannot use an implicit fractional final period").format(lease.name))
		from propms.auto_custom import getDateMonthDiff

		service_end = end
		expected_quantity = flt(getDateMonthDiff(start, end, 1)) if start <= end else 0
		if abs(expected_quantity - quantity) > 0.00001:
			frappe.throw(_("Fractional schedule quantity does not match Lease {0} end date; regenerate schedule").format(lease.name))
	else:
		service_end = getdate(add_days(add_months(start, int(quantity)), -1))
	if start < lease_start or service_end < start or (end is not None and service_end > end):
		frappe.throw(_("Service period {0} to {1} is outside Lease {2} period {3} to {4}").format(
			start, service_end, lease.name, lease_start, end or _("open-ended")
		))
	return start, service_end
