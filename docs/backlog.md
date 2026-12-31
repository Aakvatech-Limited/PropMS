# PropMS v15 Hotfix Backlog

Target: `version-15-hotfix` only. This is the canonical task register for v15 maintenance. Prioritize stability, security, accounting integrity and compatibility. New features require explicit approval; assess v16 fixes individually before backporting.

## Adding tasks

1. Search this entire file, open issues and open/merged PRs for the same problem. Merge additional context into the existing task rather than creating duplicates.
2. Allocate the next unused permanent ID, `PM15-001`, `PM15-002`, etc. Never reuse IDs. Use suffixes such as PM15-001.1 for independently testable subtasks.
3. Record the source (issue, PR, reproduction or user request), expected and actual behavior, affected v15 version, business impact and acceptance criteria. Mask customer identifiers and secrets.
4. Verify applicability against v15 source. Unverified reports start as Proposed; confirmed actionable tasks become Ready. Record dependencies and blockers explicitly.
5. Add one index row and one detailed entry per ID. Keep both synchronized. Do not delete completed entries; retain history and PR references.

### Priority and status

- P0: critical security, data corruption or production outage.
- P1: major operational or financial defect.
- P2: ordinary defect, reliability or compatibility improvement.
- P3: low-impact maintenance or documentation.

Lifecycle: Proposed → Ready → In Progress → PR Open → Done. Blocked and Deferred require a reason; return to Ready when resolved. Done requires merged PR and recorded acceptance evidence; deployment is tracked separately.

## Task index

| ID | Priority | Area | Summary | Status | Dependencies | PR |
| --- | --- | --- | --- | --- | --- | --- |
| PM15-007 | P1 | Lease invoicing | Honor Skip End Date when generating and billing open-ended lease schedules | Ready | Coordinate PM15-002, PM15-003 and PM15-004 | - |
| PM15-001 | P1 | Lease invoicing | Schedule rate follows the Lease Item valid at the period start, also for existing unbilled rows | Blocked (validation pending) | None | [#198](https://github.com/Aakvatech-Limited/PropMS/pull/198) |
| PM15-002 | P1 | Lease invoicing | Schedule cleanup never deletes rows linked to a Sales Invoice or Sales Order | Blocked (merged; acceptance pending) | Bench acceptance | [#200](https://github.com/Aakvatech-Limited/PropMS/pull/200) |
| PM15-003 | P1 | Lease invoicing | First partial month is planned and billed up to the month end | Ready | PM15-001 | - |
| PM15-004 | P1 | Lease invoicing | Unbilled rows that start after the lease end are removed and never billed | PR Open (draft; acceptance pending) | PM15-002 | [#207](https://github.com/Aakvatech-Limited/PropMS/pull/207) |
| PM15-005 | P2 | Lease invoicing | Invoice run gets its own job timeout and finishes a full month in one run | Blocked (merged; acceptance pending) | Bench acceptance | [#206](https://github.com/Aakvatech-Limited/PropMS/pull/206) |
| PM15-006 | P1 | Lease invoicing | Invoice run skips leases with the status Draft or Not Materialized | Blocked (merged; acceptance pending) | Bench acceptance | [#206](https://github.com/Aakvatech-Limited/PropMS/pull/206) |
| PM15-008 | P1 | Lease invoicing | Respect the configured concurrent lease limit in invoice overlap protection | Blocked (merged; acceptance pending) | Bench acceptance | [#205](https://github.com/Aakvatech-Limited/PropMS/pull/205) |

Do not treat the template below as an actual task.

## Task details

Copy this template for each new task:

```markdown
### PM15-NNN — Short actionable title
- Priority: P0/P1/P2/P3
- Status: Proposed
- Type: Bug / Security / Compatibility / Maintenance / Approved Feature
- Area:
- Source / related issue or PR:
- Affected versions:
- Business impact:
- Current behavior / reproduction:
- Expected behavior:
- Scope / out of scope:
- Dependencies / blockers:
- Acceptance criteria:
  - [ ] Observable business outcome
  - [ ] Regression test covering failure and success
- Implementation notes:
- Validation evidence (commands, results, tested SHA and environment):
- PR:
- Merge / deployment evidence:
- History (date, change, reason):
```

### PM15-007 — Honor Skip End Date when generating and billing open-ended lease schedules
- Priority: P1
- Status: Ready
- Type: Bug
- Area: Lease invoicing, `propms/lease_invoice_schedule.py`, `propms/property_management_solution/doctype/lease/lease.py`, `propms/lease_invoice.py`
- Source / related issue or PR: reported missed lease invoices, 22 Dec 2026; correction requested 28 Dec 2026. v16 backlog item 2. Related: PM15-002 (#200), PM15-003 and PM15-004 in open backlog registration PR #201; PM15-004 concerns the opposite case, a fixed-term lease.
- Affected versions: confirmed on `version-15-hotfix` (`6f41326c6ad1a94bac527fea42ab52a3c7bbe86a`); v16 hotfix also affected, with additional invoice date validation. Check other supported v15 refs before backporting.
- Business impact: recurring rent invoices can be missed for an active open-ended lease once its nominal end date passes.
- Current behavior / reproduction: `get_status_for_lease` and `is_lease_period_overlapping` treat Skip End Date as open-ended. The nightly generator nevertheless chooses `lease.end_date` whenever present (line 78); the form generator deletes unlinked rows after it (line 306), gates generation on it (line 312), and limits/prorates periods against it (lines 396–500). Example: an Active monthly lease with Skip End Date checked and a recorded end date of 30 November remains Active in December, but the schedule generator does not create December's row. The invoice creation paths also derive fractional service ends from the recorded end date (lines 174 and 386–392 of `lease_invoice.py`). Inspect bulk refresh eligibility as well.
- Expected behavior: Skip End Date means no contractual upper date limit. Generate eligible open-ended rows through a finite rolling horizon, then bill them through the normal workflow without treating the nominal end date (or a planning horizon) as a final service date.
- Scope / out of scope: update the nightly, form/bulk schedule paths and applicable invoice/service-period calculations. Keep current v15 billing cycle, advance/cutoff semantics, settings, effective rates, taxes, status rules, overlap and duplicate protection. No new field, expiry/status redesign, artificial end-date extension, data patch, or changes to existing invoices. Do not backport v16-only guards or APIs. No live data repair or automatic site-wide setting changes.
- Dependencies / blockers: coordinate shared cleanup with PM15-002 (#200) and shared date logic with PM15-003/PM15-004 (#201); independently implementable, but do not duplicate or undo those changes. IDs PM15-003 through PM15-006 are reserved in #201, hence PM15-007. Bench acceptance pending.
- Acceptance criteria:
  - [ ] Nightly and form/bulk generation create eligible rows beyond a past recorded end date when Skip End Date is checked, including the next due monthly invoice; a blank end date works where the existing schema permits it. The stored end date remains unchanged.
  - [ ] Use a bounded rolling generation horizon (existing nightly end of next month for period starts) for open-ended leases; a multi-month period starting within it retains its complete service period and quantity, never artificially prorated at the horizon or nominal end date.
  - [ ] Service dates and quantities on the generated invoice and lines match the planned period, including legitimate fractional periods; periods do not overlap. Preserve the original v15 anchor, existing advance/cutoff and any enabled scheduling settings; do not create new historical rows contrary to existing policy.
  - [ ] A fixed-term lease with Skip End Date off retains its existing cutoff and final-period proration; coordinate any correction to post-end billing with PM15-004.
  - [ ] Only genuinely obsolete, unlinked rows may be cleaned up. No otherwise-valid open-ended row is deleted solely for exceeding the recorded end date; draft/submitted Sales Invoice and Sales Order links are protected. Repeating scheduling and invoice jobs creates no duplicate periods or invoices.
  - [ ] Closed, terminated and cancelled leases do not acquire new recurring invoices. Preserve existing status/expiry semantics, permitted historical billing, effective-rate, tax and overlap checks.
  - [ ] Regression tests cover nightly, form/bulk, normal invoice creation, past and blank end dates, fixed term, monthly and multi-month periods, mid-month anchors, horizon, advance/cutoff, linked-row preservation and reruns. Document existing settings and a safe preview/catch-up procedure; no live invoicing during validation.
- Implementation notes: centralize the effective contractual end check where practical; distinguish the finite planning horizon from the actual end date. Use existing v15 APIs and cleanup helper. Do not save parent Lease or change `end_date` to force billing.
- Validation evidence (commands, results, tested SHA and environment): read-only source review of exact hotfix head `6f41326c6ad1a94bac527fea42ab52a3c7bbe86a` confirms the defect. No Bench tests or production writes performed; integrated regression tests required.
- PR: none yet (implementation)
- Merge / deployment evidence: none yet
- History (date, change, reason):
  - 2026-12-28: registered as Ready because the v15 source confirms that Skip End Date is ignored by the schedule end bound and form generation.

### PM15-001 — Schedule rate follows the Lease Item valid at the period start
- Priority: P1
- Status: Blocked (merged; acceptance validation pending)
- Type: Bug
- Area: Lease invoicing, `propms/lease_invoice_schedule.py`, `propms/lease_invoice.py`
- Source / related issue or PR: axessio, production finding of 21 Dec 2026. Related: v16 backlog item 1 (`docs/backlog.md` on `version-16-hotfix`, #192, #194) and #180 (unit in the schedule key, not part of this task). The guard that rejects the rows came with #190.
- Affected versions: `version-15` (4b85bd2) and `version-15-hotfix` (68cdb84), same code in both. v16 already covers PM15-001.1, but not PM15-001.2.
- Business impact: rent invoices are not created. On one production site with 528 active leases, 104 of the 257 invoice groups rejected by the run of 22 Dec 2026 failed with "has outdated rate", the largest single cause. Another 66 unbilled rows on 57 leases for January 2027 carry an outdated rate and will be rejected from 1 Jan 2027.
- Current behavior / reproduction: with `use_valid_from_date` on, the nightly `make_lease_invoice_schedule` writes rows up to the end of the next month.
  - Cause 1: the rate comes from the Lease Item with the latest `valid_from <= today`, not from the one valid at the start of the period. Example: a lease has rate 100, and rate 110 valid from 1 Jan 2027. The run of 22 Dec 2026 writes the January row with 100.
  - Cause 2: a row that exists is skipped and never updated. Example: rate 110 valid from 1 Jan 2027 is entered after the January row was written with 100. The row keeps 100.
  - In both cases `_assert_schedule_rates_current` selects 110 for January and throws, so no invoice is created until someone corrects the row by hand.
- Expected behavior: the schedule run and the guard select the same Lease Item for a period, and the schedule run corrects unbilled rows itself.
- Scope / out of scope:
  - PM15-001.1: a new row takes its rate from the Lease Item valid at the start of its period.
  - PM15-001.2: each schedule run updates `rate` on the existing unbilled rows of the leases it processes, for rows dated on or after Invoice Start Date. Unbilled means that neither `invoice_number` nor `sales_order_number` is set.
  - Out of scope: `property_unit` in the schedule key (#180), changes to fields other than `rate`, the lease statuses the run selects, the Lease Item lock and the correction of billed periods (v16 backlog item 1).
- Dependencies / blockers: no DocType change or data patch. Acceptance remains blocked on Bench regression, real invoice generation and concurrency checks, and CI verification.
- Acceptance criteria:
  - [ ] Cause 1: the January row is created with 110, the December row keeps 100, and both pass `_assert_schedule_rates_current`.
  - [ ] Cause 2: the next schedule run changes the unbilled January row from 100 to 110, and the invoice run then creates the invoice.
  - [ ] A row linked to a Sales Invoice or Sales Order, draft or submitted, keeps its rate.
  - [ ] If the valid Lease Item has amount 0, the unbilled row gets rate 0 and is not invoiced. If the amount changes again later, the row follows.
  - [ ] If no Lease Item is valid at the start of the period, an existing row stays unchanged and the guard still reports it.
  - [ ] A second run without Lease Item changes writes nothing.
  - [ ] With `use_valid_from_date` off, the rates of new and existing rows are the same as before this change.
  - [ ] Regression tests cover each point above, and the tests for causes 1 and 2 fail on 68cdb84.
- Implementation notes:
  - Move the selection in `_assert_schedule_rates_current` into one helper and use it in the schedule run and in the guard. This also keeps rows without `valid_from` and rows with the same `valid_from` consistent.
  - The period start is `schedule_start_date`, or `date_to_invoice` when that is empty, as in the guard.
  - Keep the guard. It still protects against changes made between the schedule run and the invoice run.
  - Update the schedule row only. Do not save the parent Lease, because `Lease.validate` also changes the Property status.
- Validation evidence (commands, results, tested SHA and environment): both causes reproduced on 68cdb84 by running the unmodified `make_lease_invoice_schedule` and `_assert_schedule_rates_current` against an in-memory stub of Frappe. No bench test yet. Production counts are from read-only queries and the Error Log of 22 Dec 2026.
- PR: [#198](https://github.com/Aakvatech-Limited/PropMS/pull/198) merged on 2026-12-24; [formatting follow-up branch](https://github.com/Aakvatech-Limited/PropMS/tree/fix/v15-pm15-001-ci-format).
- Merge / deployment evidence: #198 merged as `a34073bf25db183afe76e3b99c5a05c112311e6e` on 2026-12-24; deployment not verified.
- History (date, change, reason):
  - 2026-12-22: registered as Ready, because both causes are confirmed in the v15 source.
  - 2026-12-24: implemented shared effective-date selection and unlinked row reconciliation, including zero rates, under the invoice lease lock; restricted schedule endpoint to POST and check Lease write permission before direct rate updates. No schema change. Five isolated Python tests of transcribed selection/reconciliation logic passed. Six repository regression tests added but not run on a bench; full checkout, exact-head package/controller audit, concurrency, real invoice creation and CI remain unverified. No acceptance checkboxes marked complete until bench evidence. PM15-002 is separately proposed in open PR #197 and not included.
  - 2026-12-25: verified #198 merged with the original PR head failing only the Ruff formatter in pre-commit ([run 51486511178](https://github.com/Aakvatech-Limited/PropMS/actions/runs/51486511178)); other three workflows passed. Applied the exact seven formatter hunks from that run to the three affected Python files; context matched and remote file contents re-read. No behavior change intended. New CI and Bench acceptance remain pending; do not mark Done. PM15-002 remains in separate open PR #197 and is not implemented here.

  - 2026-12-28: #199 merged on 2026-12-27; all four workflows (No Raw SQL, Semantic Commits, Linters, Pre-commit) passed at `18783ba5a567cf2af1b043b71e963903b8feff53`. Bench acceptance remains blocked.

### PM15-002 — Schedule cleanup never deletes billed rows
- Priority: P1
- Status: Blocked (merged; acceptance validation pending)
- Type: Bug
- Area: Lease invoicing, `propms/lease_invoice_schedule.py`, `propms/property_management_solution/doctype/lease/lease.py`
- Source / related issue or PR: axessio, production finding of 23 Dec 2026. v16 already has this protection: commit 44c5042 for the nightly run, #91 for the form action.
- Affected versions: `version-15` (4b85bd2) and `version-15-hotfix` (0ef0c85), same code in both.
- Business impact: the link between a billed period and its invoice is lost, so the schedule can no longer be reconciled with the ledger. On one production site, the nightly run deleted 527 rows on 59 leases between 16 Oct and 12 Dec 2026 although their invoice still exists. 313 of these invoices are submitted. The invoices themselves are not changed.
- Current behavior / reproduction: the cleanup deletes schedule rows without checking `invoice_number` or `sales_order_number`. Billed means below that one of the two is set.
  - Nightly `make_lease_invoice_schedule`: deletes the billed rows of every item code that is no longer in the Lease Item table. Example: a lease bills "Garage" from January to September, then the item is replaced by "Garage with VAT". The next run deletes all nine billed "Garage" rows.
  - Form action `make_lease_invoice_schedule` in `lease.py`: deletes billed rows in three places, namely rows that start after the lease end date, rows before Invoice Start Date, and rows of a removed item code.
- Expected behavior: a billed row is never deleted by a cleanup. Unbilled rows are still removed as before.
- Scope / out of scope:
  - PM15-002.1: protect billed rows in the nightly run.
  - PM15-002.2: protect billed rows in all three deletions of the form action.
  - Out of scope: other v16 changes from 44c5042 and #91, restoring rows that are already deleted, retroactive rows for an item code that is added later (#180).
- Dependencies / blockers: none. No DocType change and no data patch. PM15-001 changes the same function in `lease_invoice_schedule.py`, so both tasks fit in one PR.
- Acceptance criteria:
  - [ ] Nightly run: after an item code is removed from the lease, its rows with an invoice or a Sales Order stay, and its unbilled rows are deleted.
  - [ ] Form action: billed rows stay in all three cases listed above, and unbilled rows are deleted.
  - [ ] A row linked to a draft invoice is protected in the same way as a row linked to a submitted invoice.
  - [ ] The invoice run does not bill a protected row again.
  - [ ] Regression tests cover each point above, and the tests for billed rows fail on 0ef0c85.
- Implementation notes:
  - `lease.py` reads `invoice_number` but not `sales_order_number` in these queries, so add the field.
  - Use one shared check for "billed" in both files.
- Validation evidence (commands, results, tested SHA and environment): all four deletions reproduced on 0ef0c85 by running both unmodified functions against an in-memory stub of Frappe. No bench test yet. Production counts are from the Deleted Document records of the nightly run, matched with the Sales Invoices that exist on 23 Dec 2026.
- PR: [#200](https://github.com/Aakvatech-Limited/PropMS/pull/200) (draft); registration PR #197 merged on 2026-12-27.
- Merge / deployment evidence: #200 confirmed merged; deployment not verified.
- History (date, change, reason):
  - 2026-12-23: registered as Ready, because the deletions are confirmed in the v15 source and in production data.
  - 2026-12-28: PM15-002.1 and PM15-002.2 implemented at all four cleanup call sites, using a shared guard for both invoice and order links. A candidate without links is re-read under the existing invoice lease lock and a row lock before normal deletion; missing or moved rows are skipped. Frappe v15 get_value supports for_update. Four isolated helper tests passed with Frappe and lease locking mocked (helper blob `cd6e627b8a6fe15531e8acd489d4f80068fe3cf6`, initial test blob `62633e9f47f3bc3ad0c942610e9d04dd0d830673`); two additional route tests committed but not executed on Bench. Actual invoice generation, concurrency, installed-site permissions, full controller/package audit and CI remain pending. No schema change or data repair. No acceptance boxes marked complete until integrated validation.
  - 2026-12-29: #200 confirmed merged. Original head `8be8f2bedbc8e0053bc3221d76589b08a4217e31`: No Raw SQL, Linters and Semantic Commits passed, Pre-commit failed; follow-up investigation and Bench validation remain pending.


### PM15-003 — First partial month is planned and billed up to the month end
- Priority: P1
- Status: Ready
- Type: Bug
- Area: Lease invoicing, `propms/lease_invoice_schedule.py`, `propms/lease_invoice.py`
- Source / related issue or PR: axessio, production finding of 28 Dec 2026. Related: v16 backlog item 1 (`docs/backlog.md` on `version-16-hotfix`), "First period" in the target model. v16 already plans the first month, but still bills it as start date plus one month.
- Affected versions: `version-15` (4b85bd2) and `version-15-hotfix` (6f41326), same code in both.
- Business impact: rent for the first month, or for the month after it, is not invoiced. On one production site, 14 of the 46 leases that started in 2026 started after the first day of a month. The nightly run planned the first month of none of them and logged no error. The rows were then added by hand, and the invoice run still cannot bill them all: on 6 leases the first month is rejected, on 5 leases the first full month. These are 11 of the 87 overlap rejections per day. On the other 3 leases both invoices exist, with overlapping periods.
- Current behavior / reproduction: example with a lease that starts on 15 May. The Lease Item has rate 500 valid from 15 May and rate 1000 valid from 1 June.
  - Cause 1: the nightly `make_lease_invoice_schedule` starts at the first day of the start month (1 May) and only creates rows dated on or after the lease start. 1 May is skipped, so the first row is 1 June.
  - Cause 2: `_create_schedule_group` and `makeInvoice` calculate the period end as start plus `qty` months. A row dated 15 May with `qty` 1 is billed until 14 June. `_assert_no_period_overlap` then rejects the row that comes second: the June row, or the 15 May row if June is already billed.
- Expected behavior: the nightly run creates a first row dated on the lease start. Its service period ends on the last day of that month, and the next period starts on the first day of the following month.
- Scope / out of scope:
  - PM15-003.1: the nightly run creates the first row on the lease start date, if that date is on or after Invoice Start Date and the lease has no schedule row for this item code yet. Leases that are already planned or billed do not get a first row afterwards, so no site receives invoices for past months because of the update.
  - PM15-003.2: the invoice and its lines bill a row dated on the lease start date until the end of its last calendar month. This applies when `make_invoice_schedule_up_to_tomorrow_only` is on, because only then the next row starts on the first day of a month.
  - Out of scope: proration (the rate stays the one of the Lease Item valid on the lease start, so a site prorates with its own Lease Item row), the last partial month, `property_unit` in the schedule key (#180), and correcting the period of existing invoices.
- Dependencies / blockers: PM15-001 (merged), which selects the rate valid at the period start. No DocType change and no data patch. This task does not need to ship together with PM15-001 and PM15-002.
- Acceptance criteria:
  - [ ] In the example, the nightly run creates a row for 15 May with rate 500 and a row for 1 June with rate 1000.
  - [ ] The invoice run bills 15 to 31 May and 1 to 30 June. Both invoices are created, whichever row is billed first. The service dates on the invoice lines match the invoice period.
  - [ ] A quarterly item on the same lease is billed from 15 May to 31 July, and its next period starts on 1 August.
  - [ ] A lease that starts on 15 May and already has rows for June and July gets no row for May. A second nightly run writes nothing.
  - [ ] An item code that is added later and is valid from 1 July gets rows from 1 July on, and none for May or June.
  - [ ] Rows and periods stay the same for a lease that starts on the first day of a month, and for a lease that started before Invoice Start Date.
  - [ ] With `make_invoice_schedule_up_to_tomorrow_only` off, rows from the form action keep their current period (15 May to 14 June). A row dated in the middle of a month that is not the lease start keeps its period in both settings.
  - [ ] A second invoice for a period that is really billed already is still rejected.
  - [ ] Regression tests cover each point above, and the tests for causes 1 and 2 fail on 6f41326.
- Implementation notes:
  - The nightly run already ends its periods with `get_last_day(add_months(invoice_date, freq - 1))`. Put the period end into one helper and use it in both places that calculate it for the invoice.
  - The period start is `schedule_start_date`, or `date_to_invoice` when that is empty. Rows entered in the Lease form can have no `schedule_start_date`.
- Validation evidence (commands, results, tested SHA and environment): both causes reproduced on 6f41326 by running the unmodified `make_lease_invoice_schedule` and `_create_schedule_group` against an in-memory stub of Frappe, with both billing orders. A trial fix with the scope above gave the expected rows and periods for every example in the acceptance criteria, in the same stub. No bench test yet. Production counts are from read-only queries on 28 Dec 2026 and the Error Log of 27 Dec 2026.
- PR: none yet
- Merge / deployment evidence: none yet
- History (date, change, reason):
  - 2026-12-28: registered as Ready, because both causes are confirmed in the v15 source and in production data.

### PM15-004 — Rows after the lease end are removed and never billed
- Priority: P1
- Status: PR Open (draft; acceptance pending)
- Type: Bug
- Area: Lease invoicing, `propms/lease_invoice_schedule.py`, `propms/lease_invoice.py`
- Source / related issue or PR: axessio, production finding of 16 Dec 2026, confirmed on 28 Dec 2026. Related: PM15-002 (the shared cleanup helper) and v16 backlog item 1 on `version-16-hotfix`.
- Affected versions: `version-15` (4b85bd2) and `version-15-hotfix` (6f41326), same behavior in both.
- Business impact: tenants are invoiced for months after the end of their lease. On one production site, 77 schedule rows and 46 draft invoices on 18 leases had to be removed by hand on 16 Dec 2026. On 28 Dec 2026, two more leases that end before 1 Jan 2027 still have unbilled rows for that day. On one of them, the lease of the next tenant is billed on the same day.
- Current behavior / reproduction: the nightly run writes rows up to the end of the next month. Example: a lease has no end date, and the run of 1 December writes the January row. On 10 December the end date is set to 31 December.
  - Cause 1: the nightly run does not remove the January row. It has no cleanup by date, and it no longer reads the lease once the status is Expired. Only the form action in `lease.py` deletes rows after the end date.
  - Cause 2: the invoice run does not compare the period with the end date. `_create_schedule_group` blocks only Closed, Terminated and cancelled leases, so it creates an invoice for 1 to 31 January.
- Expected behavior: an unbilled row whose service period starts after the lease end date is removed by the nightly run and is never invoiced.
- Scope / out of scope:
  - PM15-004.1: the nightly run deletes unbilled rows that start after the end date, on every lease with an end date, whatever its status.
  - PM15-004.2: the invoice run rejects such a row, for the case that the end date changed after the last nightly run.
  - Both apply only when Skip End Date is off. `get_status_for_lease` and `is_lease_period_overlapping` already treat a lease with Skip End Date as open-ended, so these leases keep their current behavior.
  - Out of scope: the last partial month (a row that starts on or before the end date), a block for more lease statuses (v16 backlog item 1), and invoices that already exist.
- Dependencies / blockers: PM15-002 (merged), for `delete_unbilled_schedule`. No DocType change and no data patch.
- Acceptance criteria:
  - [ ] In the example, the next nightly run deletes the January row, for a lease that is still Active and for a lease that is already Expired.
  - [ ] If the end date is set after the nightly run, the invoice run creates no invoice for the January row and logs the reason. Other leases are still billed.
  - [ ] A row linked to a Sales Invoice or Sales Order stays, also when it starts after the end date.
  - [ ] An unbilled row of an Expired lease that starts on or before the end date is still invoiced.
  - [ ] A lease without an end date, and a lease with Skip End Date on, keep their rows and are billed as before.
  - [ ] If the end date is moved to a later date, the next nightly run of the active lease creates the missing rows again.
  - [ ] Regression tests cover each point above, and the tests for causes 1 and 2 fail on 6f41326.
- Implementation notes:
  - The period start is `schedule_start_date`, or `date_to_invoice` when that is empty. A row that is invoiced after the lease end for a period before it must still be billed.
  - Do not backport `_schedule_service_period` from v16 as it is. It also rejects every lease without an end date ("requires a start and end date"). On the site above, 493 of 528 active leases have no end date.
- Validation evidence (commands, results, tested SHA and environment): both causes reproduced on 6f41326 by running the unmodified `make_lease_invoice_schedule` and `_create_schedule_group` against an in-memory stub of Frappe, for an Active and an Expired lease. No bench test yet. Production counts are from read-only queries on 28 Dec 2026 and the cleanup record of 16 Dec 2026.
- PR: [#207](https://github.com/Aakvatech-Limited/PropMS/pull/207) (draft)
- Merge / deployment evidence: none yet
- History (date, change, reason):
  - 2026-12-28: registered as Ready, because both causes are confirmed in the v15 source and in production data.
  - 2026-12-30: PM15-004.1 and PM15-004.2 implemented: separate nightly cleanup of fixed-end leases across statuses when the existing scheduler setting is enabled, using Lease write permission, lease and row locks, fresh service start/end checks and PM15-002's protected deletion helper; invoice group rejects post-contract service starts before invoice creation. No new schema or patch. Three isolated Python 3.13 unittest methods passed using transcribed new helper/cleanup function bodies with stubbed Frappe date and database operations (service date vs advance date, cross-status cleanup, permission failure isolation). Three repository regression methods added, existing scheduling test fixtures isolated from the new cleanup pass. Actual repository tests, current CI, locking behavior, performance and integrated invoice generation remain unverified. PM15-003 and PM15-007 deliberately deferred to a separate cohesive date-generation change; no acceptance checkboxes closed.

### PM15-005 — Invoice run finishes a full month in one run
- Priority: P2
- Status: Blocked (merged; acceptance pending)
- Type: Bug
- Area: Lease invoicing, `propms/lease_invoice.py`
- Source / related issue or PR: axessio, production finding of 7 Dec 2026, confirmed on 28 Dec 2026. Related: "Run length" in v16 backlog item 1 on `version-16-hotfix`.
- Affected versions: `version-15` (4b85bd2) and `version-15-hotfix` (6f41326), same code in both.
- Business impact: on a site with many leases, part of the monthly rent invoices is created one or more days late. On one production site, two runs stopped after about 26 minutes with due rows left: 442 invoices on 7 Dec 2026 and 846 on 10 Dec 2026. The run of 11 Dec 2026 created the remaining 365. On 1 Jan 2027, rows of 488 leases are due on the same day.
- Current behavior / reproduction: `enqueue_lease_invoice_auto_create` calls `frappe.enqueue` with `queue="long"` and without `timeout`, so the job gets the default of the long queue, 1500 seconds (`get_queues_timeout` in Frappe v15). At 1500 seconds, RQ raises `JobTimeoutException` inside the loop. The `except Exception` in `leaseInvoiceAutoCreate` records it as a failed group and the loop continues, until the worker kills the job about 60 seconds later.
- Expected behavior: one run processes all due rows of a month.
- Scope / out of scope:
  - PM15-005.1: `enqueue_lease_invoice_auto_create` passes an explicit `timeout` of 7200 seconds.
  - Out of scope: batches that re-enqueue themselves (v16 backlog item 1), and a faster invoice creation.
- Dependencies / blockers: none. No DocType change and no data patch.
- Acceptance criteria:
  - [ ] The job is enqueued on the long queue with a timeout of 7200 seconds.
  - [ ] Order, commit per group and error logging of the run stay the same.
  - [ ] A regression test checks the arguments of the `frappe.enqueue` call.
- Implementation notes: each group is committed on its own and the lease is locked, so a run that takes longer cannot bill a row twice, even if someone starts a second run at the same time.
- Validation evidence (commands, results, tested SHA and environment): code of 6f41326, `get_queues_timeout` in Frappe `version-15` and `rq` 1.15.1 (the version Frappe v15 pins) read on 28 Dec 2026. On the production site, the first and the last invoice of the two runs are 1,552 and 1,555 seconds apart. The run processes leases by name, and the second run started at the lease where the first one had stopped. No bench test yet.
- PR: [#206](https://github.com/Aakvatech-Limited/PropMS/pull/206)
- Merge / deployment evidence: #206 merged 2026-12-29 as `9bdc23001e35d0df8ff9020c0ffee3c9dbc86ed7`; all four repository workflows passed on PR head `eb357d419a16a7a53d806435ee07aa2250150f0f`. Deployment and Bench acceptance remain unverified.
- History (date, change, reason):
  - 2026-12-28: registered as Ready, because the cause is confirmed in the source and in production data.
  - 2026-12-29: Explicit 7200-second timeout implemented; no change to queue, grouping, commits or logging. Full-month throughput remains to be measured on v15. Two local isolated unittest methods passed against a manually transcribed copy of the changed functions with mocked Frappe (timeout; status rejection and allowed-status/activation retry including link writes). Three repository tests committed at `58d64884b6823be64024898db23031ca6204a440` but not executed in Bench; the third covers group failure isolation. CI, real invoice creation, full packaging and runtime verification pending. No acceptance checkboxes closed.


### PM15-006 — Draft leases are not billed
- Priority: P1
- Status: Blocked (merged; acceptance pending)
- Type: Bug
- Area: Lease invoicing, `propms/lease_invoice.py`
- Source / related issue or PR: axessio, production finding of 15 Dec 2026, confirmed on 28 Dec 2026. Related: "Lease status" in the target model of v16 backlog item 1 (`docs/backlog.md` on `version-16-hotfix`, #194). v16 does not have this check yet either.
- Affected versions: `version-15` (4b85bd2) and `version-15-hotfix` (6f41326), same code in both.
- Business impact: invoices are created for contracts that are not signed or never came into force. On one production site, 4 draft leases with a start date of 1 Jan 2027 are due in the run of that day. One draft invoice for a lease with the status Not Materialized already exists.
- Current behavior / reproduction: the Lease form can write schedule rows before the lease is signed. The nightly schedule run only plans leases with the status Active or Renewal to Previous Lease, but `_create_schedule_group` blocks only Closed, Terminated and cancelled leases. A due row of a lease with the status Draft or Not Materialized is therefore invoiced.
- Expected behavior: the invoice run does not bill a lease with the status Draft or Not Materialized. Its rows stay open. When the lease becomes active, the next run bills them.
- Scope / out of scope:
  - PM15-006.1: `_create_schedule_group` treats Draft and Not Materialized like Closed and Terminated.
  - All other statuses stay as they are, also an empty status. An Expired lease must still be billed for open periods before its end date.
  - Out of scope: the configurable `is_active_lease` flag of the v16 Lease Status master, and rows after the lease end (PM15-004).
- Dependencies / blockers: none. No DocType change and no data patch.
- Acceptance criteria:
  - [ ] A due row of a Draft lease and of a Not Materialized lease creates no invoice. The run logs the reason and bills all other leases.
  - [ ] After the lease is set to Active, the next run bills the same row.
  - [ ] Leases with the status Active, Upcoming, Vacating, Expired, Renewal to Previous Lease, Adendum to Previous Lease or an empty status are billed as before.
  - [ ] Regression tests cover each point above, and the tests for Draft and Not Materialized fail on 6f41326.
- Implementation notes: sites that bill leases and leave them in Draft must set the correct status first. Mention this in the release notes.
- Validation evidence (commands, results, tested SHA and environment): reproduced on 6f41326 by running the unmodified `_create_schedule_group` against an in-memory stub of Frappe. Rows of a Draft and of a Not Materialized lease are invoiced, a row of a Closed lease is rejected. Production counts are from read-only queries on 28 Dec 2026. No bench test yet.
- PR: [#206](https://github.com/Aakvatech-Limited/PropMS/pull/206)
- Merge / deployment evidence: #206 merged 2026-12-29 as `9bdc23001e35d0df8ff9020c0ffee3c9dbc86ed7`; all four repository workflows passed on PR head `eb357d419a16a7a53d806435ee07aa2250150f0f`. Deployment and Bench acceptance remain unverified.
- History (date, change, reason):
  - 2026-12-28: registered as Ready, because the missing check is confirmed in the v15 source and in production data.
  - 2026-12-29: Draft and Not Materialized are rejected before rate validation or invoice creation; rows remain unlinked and can be billed when Active. Existing cancelled/Closed/Terminated guard and all other statuses preserved. Release note: sites must set the correct lease status before billing. Two local isolated unittest methods passed against a manually transcribed copy of the changed functions with mocked Frappe (timeout; status rejection and allowed-status/activation retry including link writes). Three repository tests committed at `58d64884b6823be64024898db23031ca6204a440` but not executed in Bench; the third covers group failure isolation. CI, real invoice creation, full packaging and runtime verification pending. No acceptance checkboxes closed.


### PM15-008 — Respect the configured concurrent lease limit in invoice overlap protection
- Priority: P1
- Status: Blocked (merged; integrated acceptance pending)
- Type: Bug
- Area: Lease invoicing, `propms/lease_invoice.py`, `propms/property_management_solution/doctype/lease/test_lease.py`
- Source / related issue or PR: user request 28 Dec 2026; #65/#66 (existing configurable maximum active leases); v16 backlog item 3.
- Affected versions: confirmed on `version-15-hotfix` (`dd8f89329e8d836cc1a276606b617ffe2cf11ccd`); separate v16 hotfix implementation.
- Business impact: a Property can permit multiple concurrent leases, yet the invoice overlap guard does not use that limit. The v15 site-specific component exemption may also allow overlaps without observing the configured capacity.
- Current behavior / reproduction: create two independently valid leases for the same property and customer, with the same item and overlapping service period. The guard either rejects the second invoice or bypasses protection based on a site-specific field, regardless of Property's maximum active leases.
- Expected behavior: use `Property.max_active_leases`, falling back to the system setting and default 1; allow independent concurrent lease invoices within that limit and always prevent a duplicate charge for the same lease/customer/item and overlapping service period.
- Scope / out of scope: remove the site-specific dependency from PropMS; use standard fields only. Preserve exact invoice recovery, renewal/amendment overlap checks, existing eligibility/cutoff policy, linked schedule protection and Sales Order behavior. No new fields, hooks, lease activation changes, site data changes or deployment.
- Dependencies / blockers: None for source implementation. Bench acceptance, concurrent transaction validation, packaging/controller audit and CI pending.
- Acceptance criteria:
  - [ ] Limit 2 permits two independent eligible leases for the same property/customer/item and dates, rejects a third, and counts distinct lease IDs rather than number of overlapping invoices. Property override, system fallback and default 1 work.
  - [ ] A second same-lease charge is blocked even with a higher limit; exact interrupted-run retries recover the existing draft/submitted invoice. Different item/property and cancelled-invoice behavior stays unchanged.
  - [ ] Related renewal/amendment lineages, closed/cancelled/noneligible leases and overlapping periods outside a contract are not exempt. Open-ended and valid Expired historical leases are handled according to contract dates.
  - [ ] Both manual and automatic generation use the same guard. Property-level serialization and locking reads prevent exceeding the configured overlap limit during concurrent generation; existing per-lease lock remains.
  - [ ] Regression tests cover all cases; validate real invoices and concurrent jobs on a disposable v15 Bench.
- Implementation notes: remove all customer-specific component checks in the guard; use `max_active_leases` and standard Lease fields only. Preserve the exact retry first. Use the existing v15 DB `for_update` and `get_values` APIs; do not import v16-only Lease Status helpers.
- Validation evidence (commands, results, tested SHA and environment): 11 isolated regression tests of the actual new functions and committed test class passed with Python 3.12 and Frappe DB/API stubs, 28 Dec 2026. Syntax checks passed. Frappe v15 locking-read API verified from source. Bench, concurrent jobs and real invoice creation not tested yet.
- PR: [#205](https://github.com/Aakvatech-Limited/PropMS/pull/205) (draft); v16 counterpart [#204](https://github.com/Aakvatech-Limited/PropMS/pull/204).
- Merge / deployment evidence: #205 merged on 2026-12-28 as `2c1557c64ac57a12d9103fc4f7c47c63b45b76b2`; deployment not verified.
- History (date, change, reason):
  - 2026-12-28: registered and implemented, with mocked regression evidence; integrated acceptance remains pending.
  - 2026-12-29: verified all four repository workflows passed on PR head `491192212bde22704c62ea11965a585ffa3d3cda`; Bench acceptance remains pending.


## Scheduled implementation instructions

For each daily run:
1. Refresh the target branch, this register, issues and open/merged PRs. Reconcile statuses and duplicates. Discover evidence-backed maintenance candidates if the register is empty; do not invent defects.
2. Select up to five Ready tasks, prioritizing P0 then P1/P2/P3, respecting dependencies and grouping related changes. Skip tasks already claimed by open PRs or another active batch. Never pad a batch with unrelated or unverified work.
3. Create a dedicated branch from the current v15 hotfix head. Implement the selected tasks with scoped regression tests, permission checks and backward-compatible behavior. Do not import v16-only APIs or navigation formats.
4. Follow Aakvatech Frappe PR governance and applicable frappe-maintenance CI. Verify v15 dependency metadata, Python compatibility, module/controller integrity, and clean install/upgrade migration where applicable. Assess onboarding and v15-compatible navigation/analytics impact. Prefer ORM/query builder over raw SQL.
5. Update task details and index in the same PR. Record actual results, test commands, failures, exact tested revision and outstanding validation. Mark PR Open when submitted; never mark Done merely because code was written.
6. Open one PR targeting `version-15-hotfix`, with task IDs, scope, tests, migration and blockers. Use a draft when mandatory evidence is unavailable. Link the PR to the register (follow-up commit if needed). Never merge or deploy automatically.
7. Report selected/completed/blocked tasks, PR URL, validation results and remaining eligible tasks. If none are eligible, report that without an empty PR. Use existing GitHub authorization; report genuine access failures rather than bypassing controls.

## Completion history

Retain completed tasks in the index and details with their merged PR, acceptance evidence and deployment status.
