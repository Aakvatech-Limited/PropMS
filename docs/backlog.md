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
| PM15-002 | P1 | Lease invoicing | Schedule cleanup never deletes rows linked to a Sales Invoice or Sales Order | PR Open (draft; acceptance blocked) | Bench acceptance | [#200](https://github.com/Aakvatech-Limited/PropMS/pull/200) |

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
- Status: PR Open (draft; acceptance validation blocked)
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
- Merge / deployment evidence: implementation not merged or deployed.
- History (date, change, reason):
  - 2026-12-23: registered as Ready, because the deletions are confirmed in the v15 source and in production data.
  - 2026-12-28: PM15-002.1 and PM15-002.2 implemented at all four cleanup call sites, using a shared guard for both invoice and order links. A candidate without links is re-read under the existing invoice lease lock and a row lock before normal deletion; missing or moved rows are skipped. Frappe v15 get_value supports for_update. Four isolated helper tests passed with Frappe and lease locking mocked (helper blob `cd6e627b8a6fe15531e8acd489d4f80068fe3cf6`, initial test blob `62633e9f47f3bc3ad0c942610e9d04dd0d830673`); two additional route tests committed but not executed on Bench. Actual invoice generation, concurrency, installed-site permissions, full controller/package audit and CI remain pending. No schema change or data repair. No acceptance boxes marked complete until integrated validation.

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
