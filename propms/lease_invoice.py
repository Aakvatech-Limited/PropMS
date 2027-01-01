import json
import traceback

import frappe
import frappe.permissions
import frappe.share
from erpnext.accounts.party import get_due_date
from erpnext.controllers.accounts_controller import get_taxes_and_charges
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, getdate, today


def _item_signature(items):
	"""Compare billable lines, including repeated items and their service periods."""
	return sorted(
		(
			row.get("item_code"),
			flt(row.get("qty"), 6),
			flt(row.get("rate"), 6),
			str(row.get("service_start_date") or ""),
			str(row.get("service_end_date") or ""),
		)
		for row in items
	)


def _existing_invoice(doctype, lease, customer, currency, start_date, end_date, items):
	"""Recover an already saved draft or submitted document after an interrupted run."""
	candidates = frappe.get_all(
		doctype,
		filters={
			"lease": lease,
			"customer": customer,
			"currency": currency,
			"from_date": start_date,
			"to_date": end_date,
			"docstatus": ["<", 2],
		},
		pluck="name",
		order_by="creation asc, name asc",
	)
	for name in candidates:
		existing = frappe.get_doc(doctype, name)
		if _item_signature(existing.items) == _item_signature(items):
			return existing


def _get_invoice_lease(lease_name):
	return frappe.db.get_value(
		"Lease",
		lease_name,
		[
			"property",
			"lease_status",
			"docstatus",
			"start_date",
			"end_date",
			"skip_end_date",
			"renewed_from",
			"amended_from",
		],
		as_dict=True,
	)


def _lease_lineage(lease_name, get_lease):
	"""Treat renewals/amendments as the same billing lineage, not independent leases."""
	seen = set()
	pending = [lease_name]
	while pending:
		name = pending.pop()
		if not name or name in seen:
			continue
		seen.add(name)
		lease = get_lease(name)
		if lease:
			pending.extend((lease.renewed_from, lease.amended_from))
	return seen


def _lease_covers_period(lease, start_date, end_date):
	if not lease or lease.docstatus == 2 or not lease.start_date:
		return False
	if lease.lease_status not in (
		"Active",
		"Upcoming",
		"Vacating",
		"Renewal to Previous Lease",
		"Adendum to Previous Lease",
		"Expired",
	):
		return False
	return getdate(lease.start_date) <= start_date and (
		lease.skip_end_date or not lease.end_date or end_date <= getdate(lease.end_date)
	)


def _assert_no_period_overlap(doctype, lease_name, customer, start_date, end_date, items):
	"""Allow independent concurrent leases up to the property's configured limit.

	An exact retry is handled by _existing_invoice first. A second charge for
	the same lease/item/period, or a related renewal/amendment, is never exempt.
	"""
	if doctype != "Sales Invoice":
		return

	leases = {}

	def get_lease(name):
		if name not in leases:
			leases[name] = _get_invoice_lease(name)
		return leases[name]

	lease = get_lease(lease_name)
	if not lease or not lease.property:
		frappe.throw(_("Lease {0} requires a Property").format(lease_name))
	property_name = lease.property
	# Serialize invoice decisions for this property in addition to the per-lease lock.
	# Locking reads of existing invoices/lines below see commits made while waiting.
	property_limit = frappe.db.get_value("Property", property_name, "max_active_leases", for_update=True)
	max_allowed = max(
		1,
		cint(property_limit)
		or cint(frappe.db.get_single_value("Property Management Settings", "max_active_leases"))
		or 1,
	)
	item_codes = {row.get("item_code") for row in items}
	candidates = frappe.db.get_values(
		"Sales Invoice",
		filters={
			"customer": customer,
			"from_date": ["<=", end_date],
			"to_date": [">=", start_date],
			"docstatus": ["<", 2],
		},
		fieldname=["name", "lease", "from_date", "to_date"],
		as_dict=True,
		for_update=True,
	)
	other_leases = set()
	for row in candidates:
		if not row.lease:
			continue
		other = get_lease(row.lease)
		if not other or other.property != property_name:
			continue
		existing_items = frappe.db.get_values(
			"Sales Invoice Item",
			filters={"parent": row.name},
			fieldname="item_code",
			pluck=True,
			for_update=True,
		)
		if not item_codes.intersection(existing_items):
			continue

		overlap_start = max(getdate(start_date), getdate(row.from_date))
		overlap_end = min(getdate(end_date), getdate(row.to_date))
		if (
			row.lease == lease_name
			or max_allowed == 1
			or _lease_lineage(lease_name, get_lease) & _lease_lineage(row.lease, get_lease)
			or not _lease_covers_period(lease, overlap_start, overlap_end)
			or not _lease_covers_period(other, overlap_start, overlap_end)
		):
			frappe.throw(
				_(
					"Invoice {0} already bills an overlapping period for property {1}; "
					"review the earlier invoice and lease before generating another."
				).format(row.name, property_name)
			)

		other_leases.add(row.lease)
		if len(other_leases) >= max_allowed:
			frappe.throw(
				_(
					"Overlapping lease invoices for property {0} would exceed the "
					"maximum active leases allowed ({1}); review invoice {2}."
				).format(property_name, max_allowed, row.name)
			)


def _effective_lease_item(lease_doc, item_code, start):
	"""Resolve the same effective item for schedule generation and validation."""
	matches = [
		row
		for row in lease_doc.lease_item
		if row.lease_item == item_code and (not row.valid_from or getdate(row.valid_from) <= getdate(start))
	]
	# Stable sorting preserves child-table order for equal effective dates.
	matches.sort(key=lambda row: str(row.valid_from or ""), reverse=True)
	return matches[0] if matches else None


def _assert_schedule_rates_current(lease_doc, schedules):
	"""Fail visibly rather than invoice stale schedule rates after a lease amendment."""
	use_effective = frappe.db.get_single_value("Property Management Settings", "use_valid_from_date")
	for schedule in schedules:
		start = getdate(schedule.schedule_start_date or schedule.date_to_invoice)
		matches = [row for row in lease_doc.lease_item if row.lease_item == schedule.lease_item]
		if not matches:
			frappe.throw(_("Schedule {0} refers to a removed Lease Item").format(schedule.name))
		current = (
			_effective_lease_item(lease_doc, schedule.lease_item, start) if use_effective else matches[0]
		)
		if current is None:
			frappe.throw(_("No effective Lease Item for schedule {0}").format(schedule.name))
		if abs(flt(schedule.rate, 6) - flt(current.amount, 6)) > 0.01:
			frappe.throw(
				_(
					"Schedule {0} has outdated rate {1}; Lease Item rate is {2}. "
					"Reconcile the schedule before invoicing."
				).format(schedule.name, schedule.rate, current.amount)
			)


def _lock_lease(lease):
	"""Serialize manual and scheduled generators until this transaction commits."""
	lease_table = frappe.qb.DocType("Lease")
	return (
		frappe.qb.from_(lease_table).select(lease_table.name).where(lease_table.name == lease).for_update()
	).run()


@frappe.whitelist()
def app_error_log(title, error):
	error_traceback = traceback.format_exc()
	d = frappe.get_doc(
		{
			"doctype": "Custom Error Log",
			"title": "User:" + str(title),
			"error": error_traceback,
		}
	)
	d = d.insert(ignore_permissions=True)
	# Also write to the standard Error Log, so that site monitoring sees the failure
	frappe.log_error(title="PropMS: " + str(error)[:120], message=error_traceback)
	return d


def _apply_lease_withholding_rates(doc, items, persist=False):
	"""Apply explicit scheduled WHT to supported transaction item fields."""
	for source, target in zip(items, doc.items, strict=False):
		value = source.get("withholding_tax_rate")
		if value is None or not target.meta.has_field("withholding_tax_rate"):
			continue
		rate = flt(value)
		if persist and flt(target.get("withholding_tax_rate")) != rate:
			target.db_set("withholding_tax_rate", rate, update_modified=False)
		target.withholding_tax_rate = rate


@frappe.whitelist()
def makeInvoice(
	date,
	customer,
	items,
	currency=None,
	lease=None,
	lease_item=None,
	qty=None,
	schedule_start_date=None,
	doctype="Sales Invoice",  # Allow to create Sales Invoice or Sales Order
):
	"""Create sales invoice from lease invoice schedule."""
	if not doctype:
		doctype = "Sales Invoice"
	if doctype not in ("Sales Invoice", "Sales Order"):
		frappe.throw(_("Only Sales Invoice or Sales Order can be generated from a lease"))
	frappe.db.savepoint("lease_invoice_create")
	try:
		if not customer:
			frappe.throw(_("Please select a Customer in Lease {0}").format(lease))
		company = frappe.get_value("Lease", lease, "company")
		default_tax_template = frappe.get_value("Company", company, "default_tax_template")
		if qty != int(qty):
			# it means the last invoice for the lease that may have fraction of months
			subs_end_date = frappe.get_value("Lease", lease, "end_date")
		else:
			# month qty is not fractional
			subs_end_date = add_days(add_months(schedule_start_date, qty), -1)
		items_data = frappe.parse_json(items)
		_lock_lease(lease)
		existing = _existing_invoice(
			doctype, lease, str(customer), currency, schedule_start_date, subs_end_date, items_data
		)
		if existing:
			return existing
		_assert_no_period_overlap(
			doctype, lease, str(customer), schedule_start_date, subs_end_date, items_data
		)
		is_accrued = any(item.get("enable_deferred_revenue") for item in items_data)
		invoice_posting_date = date if (is_accrued and date) else today()
		doc = frappe.get_doc(
			dict(
				doctype=doctype,
				company=company,
				posting_date=invoice_posting_date,
				set_posting_time=1 if is_accrued else 0,
				items=items_data,
				customer=str(customer),
				due_date=getDueDate(invoice_posting_date, str(customer)),
				currency=currency,
				lease=lease,
				lease_item=lease_item,
				taxes_and_charges=default_tax_template,
				from_date=schedule_start_date,
				to_date=subs_end_date,
				cost_center=getCostCenter(lease),
			)
		)
		if doc.doctype == "Sales Order":
			sales_order_date = doc.from_date
			doc.transaction_date = sales_order_date
			doc.posting_date = sales_order_date
			doc.delivery_date = doc.to_date
			if not doc.due_date or getdate(doc.due_date) < getdate(sales_order_date):
				doc.due_date = sales_order_date
		doc.set_missing_values()
		if doc.taxes_and_charges:
			getTax(doc)
		_apply_lease_withholding_rates(doc, items_data)
		doc.calculate_taxes_and_totals()
		_apply_lease_withholding_rates(doc, items_data)
		doc.insert()
		# Correct insert-time default fetching while the transaction is still a draft.
		_apply_lease_withholding_rates(doc, items_data, persist=True)

		if doctype == "Sales Order" and frappe.db.get_single_value(
			"Property Management Settings", "auto_submit_sales_order"
		):
			doc.submit()

		# Check if auto submit is enabled in Property Management Settings
		if doctype == "Sales Invoice" and frappe.db.get_single_value(
			"Property Management Settings", "auto_submit_sales_invoice"
		):
			doc.submit()

		# Roll back rather than commit an invoice with a conflicting submit-time WHT.
		for source, target in zip(items_data, doc.items, strict=False):
			value = source.get("withholding_tax_rate")
			if value is not None and target.meta.has_field("withholding_tax_rate"):
				if flt(target.get("withholding_tax_rate")) != flt(value):
					frappe.throw(_("Withholding tax rate changed during creation of {0}").format(doc.doctype))

		return doc
	except Exception:
		# A failed submission must not leave a fresh draft for the next retry.
		frappe.db.rollback(save_point="lease_invoice_create")
		raise


@frappe.whitelist()
def getTax(sales_invoice):
	# set_missing_values/insert may already populate the template. Never append it twice.
	if sales_invoice.get("taxes"):
		return
	taxes = get_taxes_and_charges("Sales Taxes and Charges Template", sales_invoice.taxes_and_charges)
	for tax in taxes:
		sales_invoice.append("taxes", tax)


@frappe.whitelist()
def getDueDate(date, customer):
	return get_due_date(
		date,
		"Customer",
		str(customer),
		frappe.db.get_single_value("Global Defaults", "default_company"),
		date,
	)


@frappe.whitelist()
def getCostCenter(name):
	property_name = frappe.db.get_value("Lease", name, "property")
	return frappe.db.get_value("Property", property_name, "cost_center")


def get_invoice_group_key(row):
	"""Schedule rows sharing this key are billed on one invoice."""
	return (row.parent, row.paid_by, row.invoice_item_group, row.date_to_invoice, row.currency)


def group_schedule_rows(rows):
	"""Split the ordered schedule rows into invoice groups, keeping their order."""
	groups = []
	for row in rows:
		if groups and get_invoice_group_key(groups[-1][-1]) == get_invoice_group_key(row):
			groups[-1].append(row)
		else:
			groups.append([row])
	return groups


def get_group_skip_reason(rows, existing_leases):
	"""Return why an invoice group cannot be billed, or None if it can.

	A group is skipped as a whole: billing only some of its rows would leave the
	rest to be picked up by a later run as a second invoice for the same period.
	"""
	lease = rows[0].parent
	if lease not in existing_leases:
		return _("Lease {0} does not exist").format(lease)
	missing_item = [row.name for row in rows if not row.lease_item]
	if missing_item:
		return _("Lease Invoice Schedule rows without Lease Item: {0}").format(", ".join(missing_item))
	return None


def log_skipped_invoice_group(rows, reason):
	frappe.get_doc(
		{
			"doctype": "Custom Error Log",
			"method": "propms.lease_invoice.leaseInvoiceAutoCreate",
			"error": _("Skipped invoice for Lease {0}, date {1}: {2}").format(
				rows[0].parent, rows[0].date_to_invoice, reason
			),
		}
	).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def leaseInvoiceAutoCreate():
	"""Generate each due group independently; a failed tenant never blocks the rest."""
	invoice_start_date = frappe.db.get_single_value("Property Management Settings", "invoice_start_date")
	if not invoice_start_date:
		frappe.throw(_("Please set Invoice Start Date in Property Management Settings"))
	rows = frappe.get_all(
		"Lease Invoice Schedule",
		filters={
			"date_to_invoice": ["between", (invoice_start_date, today())],
			"invoice_number": ["is", "not set"],
			"sales_order_number": ["is", "not set"],
			"rate": ["!=", 0],
		},
		fields=[
			"name",
			"parent",
			"paid_by",
			"invoice_item_group",
			"date_to_invoice",
			"currency",
			"document_type",
		],
		order_by="parent, paid_by, invoice_item_group, date_to_invoice, currency, name",
	)
	groups = {}
	for row in rows:
		key = (
			row.parent,
			row.paid_by,
			row.invoice_item_group,
			str(row.date_to_invoice),
			row.currency,
			row.document_type or "Sales Invoice",
		)
		groups.setdefault(key, []).append(row.name)

	result = {"generated": [], "failed": []}
	for key, names in groups.items():
		frappe.db.savepoint("lease_invoice_group")
		try:
			invoice = _create_schedule_group(key[0], names)
			frappe.db.commit()
			if invoice:
				result["generated"].append(invoice.name)
		except Exception:
			# Undo both the document and schedule links before recording the error.
			frappe.db.rollback(save_point="lease_invoice_group")
			# Retain v15's Custom Error Log and standard Error Log reporting.
			app_error_log(frappe.session.user, "Lease Invoice Auto Create failed")
			result["failed"].append({"lease": key[0], "schedules": names})
			frappe.db.commit()
	return result


def _starts_after_contract_end(lease, row):
	"""Use the service start, not the potentially advanced invoice date."""
	if not lease.end_date or cint(getattr(lease, "skip_end_date", 0)):
		return False
	start = row.schedule_start_date or row.date_to_invoice
	return bool(start and getdate(start) > getdate(lease.end_date))


def _create_schedule_group(lease_name, schedule_names):
	_lock_lease(lease_name)
	# Re-read after the lock: another worker may already have processed these rows.
	schedules = [frappe.get_doc("Lease Invoice Schedule", name) for name in schedule_names]
	pending = [row for row in schedules if not row.invoice_number and not row.sales_order_number]
	if not pending:
		return
	if len(pending) != len(schedules):
		frappe.throw(_("Partially linked invoice group requires review for Lease {0}").format(lease_name))

	# Retain v15 safeguards for orphaned schedules and missing Lease Items.
	existing_leases = {lease_name} if frappe.db.exists("Lease", lease_name) else set()
	skip_reason = get_group_skip_reason(pending, existing_leases)
	if skip_reason:
		frappe.throw(skip_reason)

	lease_doc = frappe.get_doc("Lease", lease_name)
	if lease_doc.docstatus == 2 or lease_doc.lease_status in ("Closed", "Terminated"):
		frappe.throw(
			_("Lease {0} is closed, terminated or cancelled; invoicing is blocked").format(lease_name)
		)
	if lease_doc.lease_status in ("Draft", "Not Materialized"):
		frappe.throw(_("Lease {0} is {1}; invoicing is blocked").format(lease_name, lease_doc.lease_status))
	for row in pending:
		if _starts_after_contract_end(lease_doc, row):
			frappe.throw(
				_("Schedule {0} starts after the contractual end of Lease {1}; invoicing is blocked").format(
					row.name, lease_name
				)
			)
	_assert_schedule_rates_current(lease_doc, pending)
	lease_end_date = lease_doc.end_date
	company = lease_doc.company
	items = []
	for row in pending:
		start_date = row.schedule_start_date or row.date_to_invoice
		end_date = (
			lease_end_date if row.qty != int(row.qty) else add_days(add_months(start_date, row.qty), -1)
		)
		item = {
			"item_code": row.lease_item,
			"qty": row.qty,
			"rate": row.rate,
			"cost_center": getCostCenter(lease_name),
			"withholding_tax_rate": row.tax,
			"service_start_date": str(start_date),
			"service_end_date": str(end_date),
		}
		item_doc = frappe.get_cached_doc("Item", row.lease_item)
		item["enable_deferred_revenue"] = int(bool(item_doc.enable_deferred_revenue))
		if item_doc.enable_deferred_revenue:
			account = frappe.get_cached_value(
				"Item Default", {"parent": row.lease_item, "company": company}, "deferred_revenue_account"
			) or frappe.get_cached_value("Company", company, "default_deferred_revenue_account")
			if account:
				item["deferred_revenue_account"] = account
		items.append(item)

	last = pending[-1]
	invoice = makeInvoice(
		last.date_to_invoice,
		last.paid_by,
		json.dumps(items),
		last.currency,
		lease_name,
		last.lease_item,
		last.qty,
		last.schedule_start_date or last.date_to_invoice,
		doctype=last.document_type or "Sales Invoice",
	)
	link_field = "invoice_number" if invoice.doctype == "Sales Invoice" else "sales_order_number"
	for row in pending:
		frappe.db.set_value("Lease Invoice Schedule", row.name, link_field, invoice.name)
	return invoice

	last = pending[-1]
	invoice = makeInvoice(
		last.date_to_invoice,
		last.paid_by,
		json.dumps(items),
		last.currency,
		lease_name,
		last.lease_item,
		last.qty,
		last.schedule_start_date or last.date_to_invoice,
		doctype=last.document_type or "Sales Invoice",
	)
	link_field = "invoice_number" if invoice.doctype == "Sales Invoice" else "sales_order_number"
	for row in pending:
		frappe.db.set_value("Lease Invoice Schedule", row.name, link_field, invoice.name)
	return invoice


@frappe.whitelist(methods=["POST"])
def enqueue_lease_invoice_auto_create():
	"""Enqueue leaseInvoiceAutoCreate as a background job on the 'long' queue."""
	frappe.enqueue("propms.lease_invoice.leaseInvoiceAutoCreate", queue="long", timeout=7200, now=False)
	return "Lease invoice auto creation has been queued. You will be notified once done."
