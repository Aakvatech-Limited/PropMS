import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import add_days, add_months, flt, get_first_day, get_last_day, getdate, today

from propms.auto_custom import app_error_log, makeInvoiceSchedule
from propms.lease_invoice import _effective_lease_item, _lock_lease, _starts_after_contract_end
from propms.lease_schedule_cleanup import delete_unbilled_schedule


def get_aligned_invoice_date(date):
	"""Returns the first day of the month for the given date"""
	return get_first_day(date)


def _reconcile_unbilled_rates(lease, invoice_start_date):
	"""Refresh only unlinked rows, under the same lease lock as invoice creation."""
	rows = frappe.get_all(
		"Lease Invoice Schedule",
		filters={"parent": lease.name, "date_to_invoice": (">=", invoice_start_date)},
		fields=[
			"name",
			"lease_item",
			"schedule_start_date",
			"date_to_invoice",
			"rate",
			"invoice_number",
			"sales_order_number",
		],
	)
	for row in rows:
		if row.invoice_number or row.sales_order_number:
			continue
		current = _effective_lease_item(lease, row.lease_item, row.schedule_start_date or row.date_to_invoice)
		if current is not None and flt(row.rate, 6) != flt(current.amount, 6):
			frappe.db.set_value("Lease Invoice Schedule", row.name, "rate", current.amount)


def _cleanup_post_end_schedules():
	"""Remove unlinked post-contract rows even for leases no longer Active."""
	lease_names = frappe.get_all("Lease", filters={"end_date": ["is", "set"]}, pluck="name")
	for lease_name in lease_names:
		frappe.db.savepoint("post_end_schedule_cleanup")
		try:
			lease = frappe.get_doc("Lease", lease_name)
			lease.check_permission("write")
			_lock_lease(lease_name)
			contract = frappe.db.get_value(
				"Lease", lease_name, ["end_date", "skip_end_date"], as_dict=True, for_update=True
			)
			if contract and contract.end_date and not contract.skip_end_date:
				rows = frappe.get_all(
					"Lease Invoice Schedule",
					filters={
						"parent": lease_name,
						"invoice_number": ["is", "not set"],
						"sales_order_number": ["is", "not set"],
					},
					fields=["name", "schedule_start_date", "date_to_invoice"],
				)
				for row in rows:
					if not _starts_after_contract_end(contract, row):
						continue
					current = frappe.db.get_value(
						"Lease Invoice Schedule",
						{"name": row.name, "parent": lease_name},
						[
							"name",
							"schedule_start_date",
							"date_to_invoice",
							"invoice_number",
							"sales_order_number",
						],
						as_dict=True,
						for_update=True,
					)
					if current and _starts_after_contract_end(contract, current):
						delete_unbilled_schedule(lease_name, current)
			frappe.db.commit()
		except Exception as e:
			frappe.db.rollback(save_point="post_end_schedule_cleanup")
			app_error_log(frappe.session.user, f"{lease_name}: post-contract schedule cleanup: {e}")
			frappe.db.commit()


@frappe.whitelist(methods=["POST"])
def make_lease_invoice_schedule():
	# First check if make_invoice_schedule_up_to_tomorrow_only is enabled
	settings = frappe.get_single("Property Management Settings")
	make_schedule_up_to_tomorrow = settings.get("make_invoice_schedule_up_to_tomorrow_only", 0)
	if not make_schedule_up_to_tomorrow:
		return

	# Proceed with other computations only if the setting is enabled
	use_valid_from_date = settings.use_valid_from_date
	today_date = getdate(today())
	next_month_end = get_last_day(add_months(today_date, 1))  # End of next month
	invoice_start_date = getdate(settings.get("invoice_start_date", None))

	if not invoice_start_date:
		frappe.throw(_("Please set Invoice Start Date in Property Management Settings"))

	_cleanup_post_end_schedules()

	Lease = DocType("Lease")
	query = (
		frappe.qb.from_(Lease)
		.select(Lease.name)
		.where(
			(Lease.start_date <= today_date)
			& (Lease.lease_status.isin(["Active", "Renewal to Previous Lease"]))
		)
	)
	lease_names = [row[0] for row in query.run()]

	for lease_name in lease_names:
		try:
			lease = frappe.get_doc("Lease", lease_name)
			if use_valid_from_date:
				lease.check_permission("write")
				_lock_lease(lease_name)
				lease.reload()
				_reconcile_unbilled_rates(lease, invoice_start_date)
				# Release the lease lock before continuing the existing generation loop.
				frappe.db.commit()
			lease_start = getdate(lease.start_date)
			schedule_end = getdate(lease.end_date) if lease.end_date else next_month_end

			# Use the later date between lease_start and invoice_start_date
			schedule_start = max(lease_start, invoice_start_date) if lease_start else invoice_start_date
			if not schedule_start:
				continue  # skip if no start_date

			# Clean up schedule entries for removed lease items
			lease_item_names = [li.lease_item for li in lease.lease_item]
			schedule_items = frappe.get_all(
				"Lease Invoice Schedule",
				filters={"parent": lease.name},
				fields=["name", "lease_item", "invoice_number", "sales_order_number"],
			)
			for s in schedule_items:
				if s.lease_item not in lease_item_names:
					delete_unbilled_schedule(lease.name, s)

			# Frequency map
			freq_map = {
				"Monthly": 1.0,
				"Bi-Monthly": 2.0,
				"Quarterly": 3.0,
				"6 months": 6.0,
				"Annually": 12.0,
			}

			idx = 1
			for item in lease.lease_item:
				if not item.frequency:
					continue

				freq = freq_map.get(item.frequency)
				if not freq:
					frappe.log_error(
						f"Invalid frequency '{item.frequency}' for item {item.lease_item} in lease {lease.name}",
						"Invalid Frequency",
					)
					continue

				invoice_qty = float(freq)

				# Default to base amount
				item_amount = item.amount

				# Get the first day of the month in which schedule_start falls
				invoice_date = get_first_day(schedule_start)

				# Generate invoice schedules up to next month
				while schedule_end >= invoice_date and invoice_date <= next_month_end:
					# Calculate period end as last day of the month after freq months
					invoice_period_end = get_last_day(add_months(invoice_date, freq - 1))

					# Only create schedule if date_to_invoice is between invoice start date and today + next month
					if schedule_start <= invoice_date <= next_month_end:
						exists = frappe.db.exists(
							"Lease Invoice Schedule",
							{
								"parent": lease.name,
								"lease_item": item.lease_item,
								"date_to_invoice": invoice_date,
							},
						)

						if use_valid_from_date:
							# The stored invoice date can be earlier than the service period.
							exists = exists or frappe.db.exists(
								"Lease Invoice Schedule",
								{
									"parent": lease.name,
									"lease_item": item.lease_item,
									"schedule_start_date": invoice_date,
								},
							)
							current = _effective_lease_item(lease, item.lease_item, invoice_date)
							if current is None:
								invoice_date = add_days(invoice_period_end, 1)
								continue
							item_amount = current.amount

						if not exists:
							makeInvoiceSchedule(
								invoice_date,
								item.lease_item,
								item.paid_by,
								item.lease_item,
								lease.name,
								invoice_qty,
								item_amount,
								idx,
								item.currency_code,
								item.witholding_tax,
								lease.days_to_invoice_in_advance,
								item.invoice_item_group,
								item.document_type,
							)
							frappe.db.commit()
							idx += 1

					# Move to first day of next period
					invoice_date = add_days(invoice_period_end, 1)

			frappe.msgprint(_(f"Completed invoice schedule for Lease: {lease.name}"))

		except Exception as e:
			frappe.msgprint(_(f"Error in {lease_name}. Check app error log."))
			app_error_log(frappe.session.user, f"{lease_name}: {str(e)}")
