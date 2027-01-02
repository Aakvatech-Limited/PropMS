# PropMS backlog

This file is the single source of truth for upcoming PropMS features. If a planned feature is not listed here, it is not planned. Update this file in the same pull request that starts, changes or finishes an item.

Items are in priority order. Each item records its status, target branch, scope and open questions. When an item ships, move it to **Done** with the PR numbers.

Status values: `Proposed` (not yet agreed), `Agreed` (scope accepted, not started), `In progress`, `Blocked`, `Done`.

**Branch flow:** every PR targets `version-16-hotfix` first. To bring a merged change to v15, add the label `backport-to-version-15-hotfix`. The Backport workflow (`.github/workflows/backport.yml`) then opens the v15 PR. If the cherry-pick conflicts, or the v15 code differs too much, open a separate PR against `version-15-hotfix` and link it from the v16 PR.

---

## 1. Lease invoicing: reconcile the schedule from lease items before invoicing

- **Status:** Proposed (decisions below, one part deferred)
- **Target branch:** `version-16-hotfix`, then `version-15-hotfix` (by backport label, or a separate PR if the v15 code differs)
- **Applies to:** leases billed through Lease Invoice Schedule. Parts 1 and 2 matter most when `use_valid_from_date` is enabled in Property Management Settings.
- **Main code areas:** `propms/lease_invoice_schedule.py`, `propms/lease_invoice.py`, `propms/property_management_solution/doctype/lease/lease.py`, the Lease Item and Lease Invoice Schedule DocTypes

### Problem

`make_lease_invoice_schedule` creates a schedule row once and never updates it. When a lease item changes later, for example a new rate with a later `valid_from`, the existing unbilled rows keep the old rate. The invoice run then catches the mismatch in `_assert_schedule_rates_current` and throws ("outdated rate", "crosses a Lease Item effective date", "removed Lease Item"). The invoice is not created and the tenant balance is wrong until someone fixes the schedule by hand.

The schedule should instead be reconciled from the lease items before invoicing, so the guards almost never fire.

### Current gaps found in the code

| Gap | Where | Effect |
|---|---|---|
| The schedule duplicate check uses lease, item and date only. `Lease Item.property_unit` is ignored. | `make_lease_invoice_schedule` | Two units on one lease billed with the same item code collide, and the second unit gets no schedule row |
| An unbilled row's rate is set when the row is created and never rewritten | `make_lease_invoice_schedule` | Rate changes after creation lead to rejected invoices |
| Stale rows are rejected, not repaired | `_assert_schedule_rates_current` | Missing invoices until manual cleanup |
| `valid_from` is optional, and rows without it are treated as always valid | Lease Item, rate lookup | When there are several rows per item, which rate applies is ambiguous |
| Past lease items can still be edited after they were invoiced | Lease Item | Silent retroactive changes, with no adjusting document |
| The due date comes from the customer's payment terms with the **Global Defaults company**, not the lease company | `getDueDate` | Wrong due date in multi-company setups. There is no way to set a rent due day per lease. |
| The overlap check finds other leases by `Lease.property` only, although `get_all_properties` collects item units | `Lease.validate` | A conflicting lease that holds the unit only as a lease item unit is not detected |
| `Lease Item.is_active` exists, but no PropMS code reads it | Lease Item | A dead field that confuses users |
| The invoice run uses the long queue in one job | `enqueue_lease_invoice_auto_create` | A large backlog can hit the queue timeout |
| For a lease that does not start on the first day of a month, the first row starts on the lease start date with the full frequency as qty, and the next row starts on the first day of the following month. The invoice run derives the period end as start plus qty months. | `make_lease_invoice_schedule`, `_schedule_service_period` | The first two periods overlap, and the overlap guard rejects one of them |
| The invoice run blocks only `Closed`, `Terminated` and cancelled leases. It does not use `Lease Status.is_active_lease`. | `leaseInvoiceAutoCreate` group processing | Due rows of a lease with any other non-active status are still invoiced |
| Schedule rows created from the Lease form can carry `lease_item_name` without the `lease_item` link | `lease.js`, Lease Invoice Schedule | The invoice run rejects the row ("missing Lease Item") and the invoice is not created |

Rows linked to a Sales Invoice or Sales Order are already protected from cleanup in `make_lease_invoice_schedule` on v16. The invariant below makes that a rule for every code path.

### Target model and invariants

- **Schedule key:** lease, item, unit and service period. At most one row per key.
- **First period:** the first service period of a lease that does not start on the first day of a month ends on the last day of that month.
- **Lease item link:** `lease_item` is set when a schedule row is created, on every code path, and is mandatory on Lease Invoice Schedule.
- **Unbilled rows:** rate, qty and dates come from the lease item valid at the start of the service period. They are rewritten on every schedule run.
- **Billed rows:** a row linked to a submitted Sales Invoice or Sales Order is never changed or deleted.
- **Surplus rows:** unbilled rows that no longer match a lease item are removed by the schedule run.
- **`valid_from`:** mandatory when `use_valid_from_date` is on. If there is only one row per item and unit, it defaults to the lease start date.
- **Locking:** a lease item is locked on the server once `valid_from <= today + days_to_invoice_in_advance`. Later changes go through a new lease item row with a new `valid_from`. The lock is active whenever `use_valid_from_date` is on. It has no setting of its own.
- **Retroactive changes:** an explicit correction action that adjusts the draft invoice, cancels and amends the invoice, or raises a credit or debit note when the period is closed.
- **Order of lock and correction:** the correction action ships before the lock or together with it, never after it.
- **Lease status:** the schedule run and the invoice run skip leases whose Lease Status is not marked `is_active_lease`.
- **Posting date:** an invoice is posted on the first day of its service period, also when it is created late. There is no setting for this. When that period is closed, the correction action applies.
- **Due date:** taken from `rent_due_day` and `rent_due_basis` on the Lease (calendar day or working day), in the lease company. When they are empty, the customer's payment terms apply.
- **Overlap check:** compared per unit. When a lease item has no unit, `Lease.property` is used.
- **Run length:** the invoice run works in batches of a fixed size on the default queue and commits per lease. When due rows remain, it re-enqueues itself. Every batch logs how many invoices it created and how many rows remain. When the remaining count does not fall, the run stops and reports it.

### Delivery

- **PR 1:** unit-aware schedule key, reconciling schedule run, invariant protecting billed rows, mandatory `valid_from` with a default.
- **PR 2:** server-side lock on past lease items, and the correction action for retroactive changes.
- **PR 3:** due date taken from the lease company, plus `rent_due_day` and `rent_due_basis` fields on Lease.
- **Follow-ups (small, can ship separately):** overlap check per unit, batched invoice run, posting date on the first day of the service period, first period ending at month end, lease status check in both runs, mandatory `lease_item` link on schedule rows.

### Decisions

Answers from axessio (16 Dec 2026) to the questions that were open on this item. They are part of the target model above, except number 3.

1. **Lock switch:** `use_valid_from_date` is enough. No separate setting.
2. **Due date fields:** yes. Lease gets native `rent_due_day` and `rent_due_basis` fields, with fallback to the customer's payment terms when they are empty.
3. **`is_active` on Lease Item:** deferred, see below.
4. **Posting date:** the start of the service period. No setting.
5. **Run length:** fixed-size batches that re-enqueue themselves. About 25 leases per batch is a starting point. Aakvatech sets the number.
6. **Overlap check:** per unit.

### Deferred

Not to be built yet. An entry here is not agreed by a merge of this file and is not part of the delivery above. It moves into the target model in a later PR, once its condition is met.

- **`Lease Item.is_active` (question 3):** remove the field. An item that ends without a successor gets a new row with amount 0, valid from the end date.
  **Deferred until:** axessio has switched off its own scheduled script that still writes this field every night. axessio will send the PR that lifts the deferral.

---

## 2. Lease invoicing: honor Skip End Date for open-ended leases

- **Status:** Agreed (not started)
- **Priority:** P1 — missed recurring rental invoices
- **Target branch:** `version-16-hotfix`; separately adapt to `version-15-hotfix` (PM15-007; the backlogs and invoice validation paths differ).
- **Source:** reported missed lease invoices, 22 Dec 2026; correction requested 28 Dec 2026. Confirmed by source review at `e5200c7075dee14e1ae8f4c058381930b73dafe0`.
- **Main code areas:** `propms/lease_invoice_schedule.py`, `propms/property_management_solution/doctype/lease/lease.py`, `propms/lease_invoice.py`.

### Problem

`get_status_for_lease` and `is_lease_period_overlapping` already interpret `skip_end_date` as open-ended. However, the nightly `make_lease_invoice_schedule` (line 48) uses the recorded `end_date` whenever present, even if Skip End Date is checked. The Lease form action (lines 324, 346–348, 471–475) deletes unlinked rows after that date, requires an end date, and limits/prorates new periods to it. The bulk refresh selector (`getAllLease`, line 299) also filters by end date. The invoice service-period guard (`_schedule_service_period`, lines 87–105) requires and enforces the recorded end date; fractional invoice quantities elsewhere also derive the end of service from it. An active open-ended lease can therefore stop scheduling or reject otherwise valid invoices after its nominal end date. No production records have been changed.

### Required correction and acceptance criteria

- [ ] Reuse the existing Skip End Date field. Treat a lease with it checked as having no contractual upper bound, consistent with status/overlap logic. Preserve the stored end date; do not extend it artificially or introduce a new field. Handle a blank end date as open-ended where the existing schema permits it.
- [ ] Nightly and form/bulk schedule generation for eligible open-ended leases continue through a finite rolling planning horizon (existing nightly end-of-next-month horizon for period starts). The horizon is not a contractual end: complete a monthly, bi-monthly, quarterly, half-yearly or annual period without artificial final-period proration. Respect the existing billing anchor, advance days, actual invoice date, Invoice Start Date/cutoff, and backdated opt-in.
- [ ] Align service-period validation and invoice/line service dates and quantities with that rule, including legitimate fractional periods. Keep the lower start-date bound, effective-rate/overlap/duplicate guards and existing fixed-term end-date validation; do not remove validations indiscriminately.
- [ ] Do not delete otherwise valid open-ended rows just because their dates exceed the recorded end date. Preserve all rows linked to a Sales Invoice or Sales Order (draft or submitted); only clean genuinely obsolete unlinked rows using existing safeguards.
- [ ] An eligible active lease with Skip End Date checked and a past recorded end date generates the next due schedule/invoice through the normal workflow. A blank end date is tested where supported. A fixed-term lease retains its existing end-date cutoff and final-period proration. Closed, terminated or cancelled leases must not start recurring billing; preserve status/expiry semantics and authorized historical billing.
- [ ] Regression tests cover nightly, form/bulk and invoice creation, monthly and multi-month periods crossing the nominal end date and rolling horizon, mid-month starts without overlaps, invoice-in-advance and cutoff/backdated settings, repeated runs, linked-row protection, effective rates/taxes and eligibility. Coordinate shared period/date logic with item 1; no wider reconciliation or status redesign.
- [ ] Confirm existing schedule/automatic invoice settings and document the normal safe catch-up process (preview missing periods and duplicate checks before invoicing). Do not enable settings for all sites, change lease amounts or dates, generate live invoices, or deploy a repair as part of implementation validation.

**Validation:** source review confirms the inconsistent date bounds; Bench regression tests and integrated invoice creation are required before closing. No schema change or migration/data patch is planned.

---

## 3. Lease invoicing: respect the configured concurrent lease limit

- **Status:** In progress ([#204](https://github.com/Aakvatech-Limited/PropMS/pull/204); integrated acceptance pending)
- **Priority:** P1 — legitimate recurring invoices can be rejected
- **Target branch:** `version-16-hotfix` with a separate v15 adaptation (PM15-008, [#205](https://github.com/Aakvatech-Limited/PropMS/pull/205)).
- **Source:** user request 28 Dec 2026; existing configurable maximum active leases (#65/#66), overlapping invoice guard and branch source at `cf3ab2679c64bd48ba08023095811942d5fed240`.
- **Main code areas:** `propms/lease_invoice.py`, `propms/property_management_solution/doctype/lease/test_lease.py`.

### Problem and correction

Lease activation already supports `Property.max_active_leases`, falling back through Property Management Settings to 1. The Sales Invoice overlap guard nevertheless rejects a second lease with the same customer, property, item and overlapping service period, even when the property allows multiple concurrent leases. v15 has a site-specific exception; v16 does not. Use the existing generic limit in both branches, rather than any customer-specific custom field, arrangement or billing-component concept.

- [ ] With a limit of 2, two independent, eligible leases on the same property can bill the same customer/item/service period; a third overlapping billed lease is rejected. Count distinct lease IDs, not invoices. A property override wins; zero uses the system setting and the default remains 1.
- [ ] An exact same-lease retry reuses its existing draft/submitted invoice; any further charge for the same lease/customer/item and overlapping service period is rejected even when the limit is increased. Nonmatching items/properties and cancelled invoices retain the existing behavior.
- [ ] Preserve overlap protection for related renewals/amendments, including a shared ancestor, closed/cancelled/noneligible leases and periods outside their contracts. Respect open-ended semantics when checking contractual coverage and permit legitimate historical Expired leases within their dates.
- [ ] Manual and automatic invoice paths use the same check. Serialize concurrent decisions on the Property and use locking reads of candidate invoices/lines; preserve existing per-lease locking and Sales Order behavior. Verify on a disposable Bench with simultaneous jobs, actual invoice creation and reuse.
- [ ] No new fields, settings, hooks, changes to lease activation or production records. Maasairani owns its existing custom fields; this fix has no dependency on its app.

**Validation:** eleven source-extracted regression tests of the real functions and test class passed with Frappe DB/API stubs on 28 Dec 2026 (same-lease retry, blocked duplicate, distinct lease count, limit/fallback, lineage, period/status, nonmatching lines and Sales Order behavior). Python syntax checked; real Bench and simultaneous transaction tests remain pending. Existing Frappe v16 `get_value` and `get_values` locking-read APIs verified from source. Do not mark Done until integrated evidence is recorded.

---

## 4. Lease invoicing: Weekly and Bi-Weekly Sales Orders / Sales Invoices

- **Status:** Agreed (not started)
- **Target branch:** `version-16-hotfix` only for now.
- **Source:** user request and weekly base rate confirmed on 2 Jan 2027.
- **Main code areas:** Lease Item and Lease Invoice Schedule DocTypes, `propms/property_management_solution/doctype/lease/lease.py`, `propms/lease_invoice_schedule.py`, `propms/auto_custom.py`, `propms/lease_invoice.py`.

### Problem

Both manual and nightly schedule generators currently map frequencies to months. The invoice service-period validation and `makeInvoice` also interpret quantity as months (a fractional quantity currently implies the last lease period). Adding Select options alone would therefore produce invalid periods or overlapping charges. Both Sales Order and Sales Invoice generation must use the same weekly period calculation.

### Agreed billing rules

- Add `Weekly` (every 7 days) and `Bi-Weekly` (every 14 days, not twice a calendar month) to the Lease Item frequency options. Review the hidden legacy Lease frequency field and any frequency filters for consistency.
- For either new frequency, Lease Item Amount is a **weekly base rate**. A full weekly period has quantity 1; a full bi-weekly period has quantity 2. Existing monthly and multi-month amounts remain monthly base rates without conversion or changed calculations.
- Anchor weekly periods on the lease commencement date (or a valid billing commencement under existing rules), not the beginning/end of a calendar month or week. Consecutive periods are inclusive, contiguous and non-overlapping; the next starts one day after the preceding end. Never apply the month-end alignment rule in item 1 to weekly frequencies.
- For fixed-term leases, truncate only the final incomplete period at the contractual end. Its quantity is actual inclusive service days divided by 7; multiply by the weekly rate and apply ERPNext currency precision to the resulting amount. Do not round quantity to whole weeks. For open-ended leases, use the finite rolling planning horizon in item 2 without treating it as a contract end or prorating a complete period.
- Respect existing document type, paid-by customer, currency, tax/withholding, effective rates, invoice item group, advance days, invoice start cutoff and backdated/eligibility settings. Invoice posting/due-date policy remains unchanged by this item.

### Examples

For a weekly base rate of 100 and a lease starting 6 Jan 2027:

| Frequency | Service start | Service end | Quantity (weeks) | Amount before tax |
|---|---|---|---:|---:|
| Weekly | 6 Jan | 12 Jan | 1 | 100 |
| Weekly | 13 Jan | 19 Jan | 1 | 100 |
| Bi-Weekly | 6 Jan | 19 Jan | 2 | 200 |
| Bi-Weekly (lease ends 26 Jan) | 20 Jan | 26 Jan | 1 | 100 |
| Weekly (lease ends 15 Jan) | 13 Jan | 15 Jan | 3/7 | 42.86 |

### Required implementation and acceptance criteria

- [ ] Expose the new choices and explain the weekly amount basis in the Lease Item form. Keep existing selections and data backward compatible; no global rate conversion.
- [ ] Use shared frequency/period logic in nightly, manual/form and bulk schedule generation, including the common `makeInvoiceSchedule` path. Store explicit service end and stable billing interval/unit alongside the existing service start and quantity so a generated row is not later reinterpreted as months or by a changed Lease Item frequency. Define backward-compatible behavior for legacy rows without the new metadata.
- [ ] Update `_schedule_service_period`, `makeInvoice` and schedule group handling to use actual service boundaries for Sales Invoices and Sales Orders (including header and applicable line service/delivery dates and deferred revenue). Do not derive dates using `add_months` for weekly rows or take a header range from an arbitrary final item when schedules have different service periods.
- [ ] Preserve duplicate and overlap checks, rate validation, and linked schedule rows; regeneration must not create another charge for an already billed period. Handle mid-cycle rate/frequency changes through the effective-date and reconciliation rules in item 1; never silently reinterpret a linked schedule or rewrite existing invoices/orders.
- [ ] Test both document types, manual/bulk and nightly generation, consecutive 7/14-day periods, a lease beginning mid-month, crossing month/year/leap-day boundaries, exact and partial final periods, advances/cutoffs/backdated settings, effective rates/taxes, open-ended leases (item 2), repeated runs/linked-row retention, and mixed weekly/monthly items with the same invoice date. Assert both actual document amounts and service dates.
- [ ] Regression-test Monthly, Bi-Monthly, Quarterly, 6 months and Annually, including legacy schedule rows. Verify standard DocType sync, safe upgrade, and the existing Lease navigation and billing reports/dashboard metrics for weekly periods. Document how a permitted user selects the frequency, enters a weekly amount, previews the schedule and generates the first Sales Order or Sales Invoice on a disposable supported Bench.

**Validation:** source review only; implementation, automated regression tests, migration and integrated Sales Order/Sales Invoice acceptance remain pending. No runtime code, site settings or production records are to be changed by the backlog documentation PR.

---

## Done

_Nothing yet._
