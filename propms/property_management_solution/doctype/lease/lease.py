# Copyright (c) 2018, Aakvatech and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, add_months, cint, get_last_day, getdate, now, nowdate, today

from propms.auto_custom import app_error_log, makeInvoiceSchedule
from propms.lease_billing_period import billing_period, contractual_end
from propms.lease_status_utils import get_overlap_blocking_statuses, is_active_lease_status
from propms.property_status_utils import reconcile_property_status


class Lease(Document):
	def get_all_properties(self):
		properties = set()
		if self.property:
			properties.add(self.property)
		for item in self.lease_item:
			if item.property_unit:
				properties.add(item.property_unit)
		return list(properties)

	def after_insert(self):
		"""Attach existing source URLs to every new renewal, regardless of creation path."""
		if self.renewed_from:
			copy_renewal_attachment_links(self.renewed_from, self.name)

	def on_update(self):
		for prop in self.get_all_properties():
			reconcile_property_status(prop)
		self.enqueue_schedule_after_date_change()

	def enqueue_schedule_after_date_change(self):
		previous = self.get_doc_before_save()
		if not previous or not is_active_lease_status(self.lease_status):
			return
		if any(str(previous.get(field) or '') != str(self.get(field) or '') for field in ('start_date', 'end_date', 'skip_end_date')):
			frappe.enqueue(make_lease_invoice_schedule, leasedoc=self.name, enqueue_after_commit=True)

	def on_update_after_submit(self):
		for prop in self.get_all_properties():
			reconcile_property_status(prop)
		self.enqueue_schedule_after_date_change()

	def on_cancel(self):
		for prop in self.get_all_properties():
			reconcile_property_status(prop)

	def on_submit(self):
		try:
			properties = self.get_all_properties()
			for prop in properties:
				checklist_doc = frappe.get_doc("Checklist Checkup Area", "Handover")
				if checklist_doc:
					check_list = []
					for task in checklist_doc.task:
						check = {}
						check["checklist_task"] = task.task_name
						check_list.append(check)

					frappe.get_doc(
						dict(
							doctype="Daily Checklist",
							area="Handover",
							checkup_date=self.start_date,
							daily_checklist_detail=check_list,
							property=prop,
						)
					).insert()
		except Exception as e:
			app_error_log(frappe.session.user, str(e))

	def validate(self):
		self.set_lease_status()
		self.validate_days_to_invoice_in_advance()
		self.validate_lease_tax_templates()
		try:
			properties = self.get_all_properties()
			# Lease Status Validation: Prevent multiple active leases per property
			if is_active_lease_status(self.lease_status):
				for prop in properties:
					max_allowed = (
						cint(frappe.db.get_value("Property", prop, "max_active_leases"))
						or cint(
							frappe.db.get_single_value("Property Management Settings", "max_active_leases")
						)
						or 1
					)
					conflicting_leases = frappe.db.get_all(
						"Lease",
						filters={
							"property": prop,
							"lease_status": ["in", get_overlap_blocking_statuses() or [""]],
							"name": ["!=", self.name],
							"docstatus": ["<", 2],  # Exclude cancelled
						},
						fields=["name", "start_date", "end_date", "skip_end_date"],
					)
					active_conflicts = [l for l in conflicting_leases if is_lease_period_overlapping(self, l)]
					if len(active_conflicts) >= max_allowed:
						msg = _(
							"Cannot activate lease <b>{0}</b> for property <b>{1}</b>.<br><br>"
							"• <b>Max Allowed Active Leases:</b> {2}<br>"
							"• <b>Currently Active Leases:</b> {3}<br><br>"
							"<i>Please contact Administrator if you need to increase the limit for this property.</i>"
						).format(self.name, prop, max_allowed, len(active_conflicts))
						frappe.throw(msg, title=_("Active Lease Limit Exceeded"))

			# Property status reconciliation runs after lease persistence; validation
			# must not overwrite manual facility-management or maintenance statuses.

		except frappe.ValidationError:
			raise
		except Exception as e:
			app_error_log(frappe.session.user, str(e))

	def validate_lease_tax_templates(self):
		"""Only explicit selections impose new validation; blanks preserve legacy behavior."""
		from propms.lease_tax import validate_company_tax_template

		if self.sales_taxes_and_charges_template:
			validate_company_tax_template(
				"Sales Taxes and Charges Template",
				self.sales_taxes_and_charges_template,
				self.company,
			)
		for row in self.lease_item or []:
			if row.item_tax_template:
				validate_company_tax_template(
					"Item Tax Template", row.item_tax_template, self.company
				)

	def validate_days_to_invoice_in_advance(self):
		"""Prevent changing 'Days to Invoice in Advance' once invoices have been generated."""
		if not self.is_new() and self.has_value_changed("days_to_invoice_in_advance"):
			has_generated_invoices = any(
				row.invoice_number or row.sales_order_number for row in (self.lease_invoice_schedule or [])
			)
			if not has_generated_invoices:
				has_generated_invoices = frappe.db.exists(
					"Lease Invoice Schedule",
					{
						"parent": self.name,
						"invoice_number": ["is", "set"],
					},
				)
			if has_generated_invoices:
				frappe.throw(
					_(
						"Cannot change 'Days to Invoice in Advance' after invoices have been generated for this Lease."
					),
					title=_("Field Read Only"),
				)

	def set_lease_status(self):
		"""
		Set lease status on save.

		Only system-controlled statuses are automatically changed:
		Upcoming, Active, Expired.

		All other statuses are considered manual and are not overwritten.
		"""

		if self.lease_status and self.lease_status not in get_system_controlled_statuses():
			return

		status = get_status_for_lease(self)

		if status == "Expired" and not is_automatic_lease_expiry_enabled():
			return

		if status:
			self.lease_status = status


def is_automatic_lease_expiry_enabled():
	"""Keep legacy expiry behavior when the setting has not been saved yet."""
	setting = frappe.db.get_single_value("Property Management Settings", "auto_expire_leases")
	return bool(cint(setting)) if setting is not None else True


def is_lease_period_overlapping(lease, other):
	"""Missing start counts as open towards the past, missing or skipped end as open-ended."""
	lease_end = None if lease.skip_end_date or not lease.end_date else getdate(lease.end_date)
	other_end = None if other.skip_end_date or not other.end_date else getdate(other.end_date)
	other_starts_before_lease_ends = (
		not lease_end or not other.start_date or getdate(other.start_date) <= lease_end
	)
	other_ends_after_lease_starts = (
		not other_end or not lease.start_date or other_end >= getdate(lease.start_date)
	)
	return other_starts_before_lease_ends and other_ends_after_lease_starts


def get_system_controlled_statuses():
	"""
	Statuses controlled by system automation.

	Any lease_status outside this set is treated as manually controlled
	and will not be overwritten by validate() or the daily scheduler.
	"""

	return {"Upcoming", "Active", "Expired"}


def update_lease_statuses():
	"""
	Daily scheduler method.

	Updates only system-controlled Lease statuses:
	Upcoming, Active, Expired.

	Uses frappe.db.set_value() to avoid full document save hooks,
	and adds a timeline comment for audit visibility.
	"""

	today_date = getdate(nowdate())
	system_controlled_statuses = list(get_system_controlled_statuses())

	leases = frappe.get_all(
		"Lease",
		fields=[
			"name",
			"lease_status",
			"start_date",
			"end_date",
			"skip_end_date",
		],
		filters=[
			["lease_status", "in", system_controlled_statuses],
			["docstatus", "<", 2],
		],
	)

	auto_expire = is_automatic_lease_expiry_enabled()
	for lease in leases:
		old_status = lease.lease_status
		new_status = get_status_for_lease(lease, today_date)
		if new_status == "Expired" and not auto_expire:
			continue

		if not new_status or new_status == old_status:
			continue

		frappe.db.set_value(
			"Lease",
			lease.name,
			"lease_status",
			new_status,
			update_modified=True,
		)

		doc = frappe.get_doc("Lease", lease.name)
		doc.add_comment(
			"Info",
			_("Lease Status automatically changed from {0} to {1} by daily scheduler.").format(
				old_status or "blank", new_status
			),
		)

	# Scheduler entry point, not a document hook: the batch has to be durable.
	frappe.db.commit()  # nosemgrep


def get_status_for_lease(lease, today_date=None):
	"""
	Return calculated Lease Status.

	Rules:
	- Future start_date => Upcoming
	- start_date <= today and end_date >= today => Active
	- end_date < today => Expired
	- If skip_end_date is checked, do not mark as Expired
	- end_date equal to today remains Active until the next day
	"""

	today_date = today_date or getdate(nowdate())

	start_date = getdate(lease.start_date) if lease.start_date else None
	end_date = getdate(lease.end_date) if lease.end_date else None
	skip_end_date = bool(lease.skip_end_date)

	if start_date and start_date > today_date:
		return "Upcoming"

	if not skip_end_date and end_date and end_date < today_date:
		return "Expired"

	if start_date and start_date <= today_date:
		if skip_end_date or not end_date or end_date >= today_date:
			return "Active"

	return None


@frappe.whitelist()
def getAllLease():
	# Below is temporarily created to manually run through all lease and refresh lease invoice schedule. Hardcoded to start from 1st Jan 2020.
	frappe.msgprint(
		_("The task of making lease invoice schedule for all users has been sent for background processing.")
	)
	invoice_start_date = frappe.db.get_single_value("Property Management Settings", "invoice_start_date")
	if not invoice_start_date:
		frappe.throw(_("Please set Invoice Start Date in Property Management Settings"))
	lease_list = frappe.get_all("Lease", filters={"end_date": (">=", invoice_start_date)}, fields=["name"])
	# frappe.msgprint("Working on lease_list" + str(lease_list))
	lease_list_len = len(lease_list)
	frappe.msgprint(_("Total number of lease to be processed is {0}").format(lease_list_len))
	for lease in lease_list:
		make_lease_invoice_schedule(lease.name)


# def on_update(self):
@frappe.whitelist()
def make_lease_invoice_schedule(leasedoc):
	# frappe.msgprint("This is the parameter passed: " + str(leasedoc))
	lease = frappe.get_doc("Lease", str(leasedoc))
	lease.check_permission('write')
	frappe.db.get_value('Lease', lease.name, 'name', for_update=True)
	lease.reload()
	try:
		contract_end = contractual_end(lease)
		if lease.docstatus == 2:
			return
		schedule_end = contract_end or get_last_day(add_months(getdate(today()), 1))
		# Delete unnecessary records after lease end date
		lease_invoice_schedule_list = frappe.get_list(
			"Lease Invoice Schedule",
			fields=[
				"name",
				"parent",
				"lease_item",
				"invoice_number",
				"sales_order_number",
				"date_to_invoice",
			],
			filters={"parent": lease.name, "schedule_start_date": (">", contract_end)},
			parent_doctype="Lease",
		) if contract_end else []
		for lease_invoice_schedule in lease_invoice_schedule_list:
			if not (
				lease_invoice_schedule.get("invoice_number")
				or lease_invoice_schedule.get("sales_order_number")
			):
				frappe.delete_doc("Lease Invoice Schedule", lease_invoice_schedule.name)
		# Historical leases are explicitly opt-in; invoice cutoff is always enforced.
		allow_backdated = cint(frappe.db.get_single_value(
			"Property Management Settings", "allow_backdated_lease_invoice_schedule"
		))
		invoice_start_date = frappe.db.get_single_value(
			"Property Management Settings", "invoice_start_date"
		)
		invoice_start_date = getdate(invoice_start_date) if invoice_start_date else None
		if allow_backdated and not invoice_start_date:
			frappe.throw(_("Please set Invoice Start Date in Property Management Settings"))
		if (
			lease.lease_item
			and lease.start_date
			and schedule_end >= getdate(lease.start_date)
			and (allow_backdated or schedule_end >= getdate(today()))
		):
			# Clean up records that are no longer required, i.e. of unnecessary lease items and unnecessary dates
			# Records before Invoice Start Date

			if invoice_start_date:
				lease_invoice_schedule_list = frappe.get_list(
					"Lease Invoice Schedule",
					fields=["name", "parent", "invoice_number", "sales_order_number", "date_to_invoice"],
					filters={
						"parent": lease.name,
						"date_to_invoice": ("<", invoice_start_date),
					},
					parent_doctype="Lease",
				)
				for lease_invoice_schedule in lease_invoice_schedule_list:
					if not (
						lease_invoice_schedule.get("invoice_number")
						or lease_invoice_schedule.get("sales_order_number")
					):
						frappe.delete_doc("Lease Invoice Schedule", lease_invoice_schedule.name)
			# Records of lease_items that no longer existing in lease.lease_item
			lease_invoice_schedule_list = frappe.get_list(
				"Lease Invoice Schedule",
				fields=[
					"name",
					"parent",
					"lease_item",
					"invoice_number",
					"sales_order_number",
					"date_to_invoice",
				],
				filters={"parent": lease.name},
				parent_doctype="Lease",
			)
			lease_items_list = frappe.get_list(
				"Lease Item",
				fields=["name", "parent", "lease_item"],
				filters={"parent": lease.name},
				parent_doctype="Lease",
			)
			# Create list of lease items that are part of lease.lease_item
			lease_item_name_list = [lease_item["lease_item"] for lease_item in lease_items_list]
			for lease_invoice_schedule in lease_invoice_schedule_list:
				if lease_invoice_schedule.lease_item not in lease_item_name_list:
					if not (
						lease_invoice_schedule.get("invoice_number")
						or lease_invoice_schedule.get("sales_order_number")
					):
						frappe.delete_doc("Lease Invoice Schedule", lease_invoice_schedule.name)
			item_invoice_frequency = {
				"Monthly": 1.00,  # .00 to make it float type
				"Bi-Monthly": 2.00,
				"Quarterly": 3.00,
				"6 months": 6.00,
				"Annually": 12.00,
			}
			idx = 1
			use_effective = frappe.db.get_single_value('Property Management Settings', 'use_valid_from_date')
			seen_items = set()
			for item in lease.lease_item:
				if item.lease_item in seen_items:
					continue
				seen_items.add(item.lease_item)
				lease_invoice_schedule_list = frappe.get_all(
					"Lease Invoice Schedule",
					fields=[
						"name",
						"parent",
						"lease_item",
						"schedule_start_date",
						"qty",
						"invoice_number",
						"sales_order_number",
						"date_to_invoice",
					],
					filters={"parent": lease.name, "lease_item": item.lease_item},
					order_by="schedule_start_date asc, creation asc",
				)
				# Get the latest item frequency incase lease was changed.
				frequency_factor = item_invoice_frequency.get(item.frequency, "Invalid frequency")
				if frequency_factor == "Invalid frequency":
					message = (
						"Invalid frequency: "
						+ str(item.frequency)
						+ " for "
						+ str(leasedoc)
						+ " not found. Contact the developers!"
					)
					frappe.log_error("Frequency incorrect", message)
					break

				end_date = getdate(lease.end_date)

				# Separate invoiced / sales ordered schedules from un-invoiced schedules
				invoiced_schedules = []
				for sched in lease_invoice_schedule_list:
					if sched.invoice_number or sched.sales_order_number:
						invoiced_schedules.append(sched)
					else:
						frappe.delete_doc("Lease Invoice Schedule", sched.name)

				# Keep linked schedules immutable and fill gaps from the original cycle.
				# A linked document's service dates, not a rounded quantity, determine
				# where an already billed partial period ends.
				billed_periods = {}
				for sched in invoiced_schedules:
					period_start = getdate(sched.schedule_start_date or sched.date_to_invoice)
					doctype = "Sales Invoice" if sched.invoice_number else "Sales Order"
					linked = frappe.get_doc(doctype, sched.invoice_number or sched.sales_order_number)
					matching = [line for line in linked.items if
						line.item_code == item.lease_item and line.get("service_start_date")
						and getdate(line.service_start_date) == period_start and line.get("service_end_date")]
					if matching:
						period_end = max(getdate(line.service_end_date) for line in matching)
					elif linked.get("from_date") and linked.get("to_date") and getdate(linked.from_date) == period_start:
						period_end = getdate(linked.to_date)
					else:
						frappe.throw(_("Cannot determine a linked billing period for schedule {0}").format(sched.name))
					if period_end < period_start:
						frappe.throw(_("Invalid linked billing period; review before rebuilding"))
					if period_start in billed_periods:
						frappe.throw(_("Duplicate linked schedule start {0}; review before rebuilding").format(period_start))
					billed_periods[period_start] = period_end
					idx += 1

				invoice_date = getdate(lease.start_date)
				while end_date >= invoice_date:
					if invoice_date in billed_periods:
						invoice_date = getdate(add_days(billed_periods[invoice_date], 1))
						continue
					invoice_period_end, invoice_qty = billing_period(invoice_date, frequency_factor, contract_end)
					if any(start <= invoice_period_end and end >= invoice_date for start, end in billed_periods.items()):
						frappe.throw(_("Existing linked schedule overlaps a proposed period; review before rebuilding"))
					date_to_invoice = getdate(add_days(
						invoice_date, -(lease.days_to_invoice_in_advance or 0)
					))
					if invoice_start_date and date_to_invoice < invoice_start_date:
						invoice_date = getdate(add_days(invoice_period_end, 1))
						continue
					effective_item = item
					if use_effective:
						candidates = [row for row in lease.lease_item if row.lease_item == item.lease_item
							and row.valid_from and getdate(row.valid_from) <= invoice_date]
						if candidates:
							effective_item = max(candidates, key=lambda row: getdate(row.valid_from))
					makeInvoiceSchedule(
						invoice_date,
						item.lease_item,
						effective_item.paid_by,
						item.lease_item,
						lease.name,
						invoice_qty,
						effective_item.amount,
						idx,
						effective_item.currency_code,
						effective_item.witholding_tax,
						lease.days_to_invoice_in_advance,
						effective_item.invoice_item_group,
						effective_item.document_type,
					)
					idx += 1
					invoice_date = getdate(add_days(invoice_period_end, 1))

	except Exception:
		# Let the request/worker roll back a partial schedule rebuild.
		raise



def copy_renewal_attachment_links(source_lease_name, renewal_lease_name):
	"""Create File links pointing to the existing bytes; never copy or re-upload files.

	Safe to call repeatedly, including in a migration patch: duplicate URLs and
	attachment field links on the renewal are skipped. Source files stay intact.
	"""
	if not source_lease_name or source_lease_name == renewal_lease_name:
		return 0

	source_lease = frappe.get_doc("Lease", source_lease_name)
	renewal_lease = frappe.get_doc("Lease", renewal_lease_name)
	if renewal_lease.renewed_from != source_lease_name:
		frappe.throw(_("Renewal must reference its source Lease before attachments are linked"))
	if source_lease.company != renewal_lease.company or source_lease.lease_customer != renewal_lease.lease_customer:
		frappe.throw(_("Cannot inherit attachments across different lease companies or customers"))

	files = frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Lease", "attached_to_name": source_lease_name, "is_folder": 0},
		fields=["name", "file_url", "attached_to_field"],
		order_by="creation asc",
	)
	existing = frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Lease", "attached_to_name": renewal_lease_name, "is_folder": 0},
		fields=["file_url", "attached_to_field"],
	)
	links = {(row.file_url, row.attached_to_field or "") for row in existing if row.file_url}
	created = 0
	for file in files:
		key = (file.file_url, file.attached_to_field or "")
		if not file.file_url or key in links:
			continue
		# Frappe v16 create_attachment_copy reuses file_url/content rather
		# than copying binary content. The original File remains untouched.
		frappe.get_doc("File", file.name).create_attachment_copy(
			"Lease", renewal_lease_name, attached_to_field=file.attached_to_field,
			ignore_permissions=True,
		)
		links.add(key)
		created += 1
	return created


@frappe.whitelist()
def initiate_lease_renewal(source_lease_name):
	# 1. Permission checks
	if not any(r in frappe.get_roles() for r in ["Property Manager", "System Manager"]):
		frappe.throw(
			_(
				"You are not authorized to renew leases. Only Property Managers and System Managers can perform this action."
			),
			frappe.PermissionError,
		)

	# 2. Fetch source document
	source_doc = frappe.get_doc("Lease", source_lease_name)

	# 3. Status checks
	if source_doc.lease_status not in ["Active", "Expired"]:
		frappe.throw(
			_("Lease {0} is not eligible for renewal. Status must be Active or Expired.").format(
				source_lease_name
			),
			frappe.ValidationError,
		)

	# 4. Duplicate renewal check (ignoring terminated or aborted renewals)
	duplicate_exists = frappe.db.exists(
		"Lease",
		{"renewed_from": source_lease_name, "lease_status": ["not in", ["Not Materialized", "Terminated"]]},
	)
	if duplicate_exists:
		frappe.throw(
			_("A renewal lease already exists for this lease: {0}").format(duplicate_exists),
			frappe.ValidationError,
		)

	# 5. Clone Lease using standard frappe.copy_doc
	new_lease = frappe.copy_doc(source_doc)
	new_lease.set("lease_invoice_schedule", [])  # Clear old invoice schedules

	# Set renewal reference fields
	new_lease.renewed_from = source_lease_name
	new_lease.lease_status = "Renewal to Previous Lease"
	new_lease.renewal_initiated_by = frappe.session.user

	# Calculate dates
	if source_doc.end_date:
		new_lease.start_date = add_days(source_doc.end_date, 1)
		if source_doc.start_date:
			duration_days = (getdate(source_doc.end_date) - getdate(source_doc.start_date)).days
			new_lease.end_date = add_days(new_lease.start_date, duration_days)
	else:
		new_lease.start_date = today()

	# Update valid_from date for items
	for item in new_lease.lease_item:
		item.valid_from = new_lease.start_date

	# Insert and save the new Lease as draft
	new_lease.insert(ignore_permissions=True)

	# Post a message/comment to the old lease with initiator and link details
	comment_text = _(
		"Lease renewal draft <a href='/desk/lease/{0}'><b>{0}</b></a> has been initiated by <b>{1}</b> on <b>{2}</b>."
	).format(new_lease.name, frappe.session.user, frappe.utils.formatdate(today()))
	source_doc.add_comment(text=comment_text)

	return new_lease.name
