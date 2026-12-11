# PropMS — Product backlog

Single source of truth for generic PropMS development, ERPNext integration and implementation readiness. Target: Frappe/ERPNext v16 (with `version-16-hotfix` as base and structured backporting/sync with `version-15`). No tenant-specific defaults or commercial commitments.

## Tracking rules

Stable PM IDs; statuses: Pending assessment, Pending, In progress, Partial, Reported implemented (unverified), Verified, Blocked, Deferred. Additional items may overlap existing capabilities: inspect and reuse before coding; cross-link duplicates instead of implementing twice. For each item maintain priority (initially unassigned), owner, dependencies, PR/commit, test evidence, limitations and acceptance outcome in the item or linked tracking record. No item is Verified without evidence. Configurable policies must be approved before financial posting. Separate reusable app features from site configuration and optional integrations.

## Lease invoicing: target state model and invariants

Source: *PropMS lease invoicing: target state model and invariants* (applies when `use_valid_from_date` is enabled; repairs the invoice schedule from lease items before invoicing instead of rejecting rows afterwards).

### PR 1 — Unit-aware schedule reconciliation (`feat/unit-aware-lease-invoice-schedule`)
- **PM-001** — Pending assessment — **Unit-aware schedule key.** Change `Lease Invoice Schedule` key from `(lease, item, date)` to `(lease, item, unit, service_period)`. Acceptance: verify unique schedule generation per lease, item, unit and service period without collisions across units.
- **PM-002** — Pending assessment — **Service-period-start rate resolution.** Resolve unbilled schedule row rates from the `Lease Item` valid at the service period start and rewrite them on every schedule run (instead of freezing at creation from the latest item as of today). Acceptance: verify rate updates on unbilled rows when `Lease Item` rates or effective dates change.
- **PM-003** — Pending assessment — **Schedule repair on run.** Repair stale or surplus unbilled `Lease Invoice Schedule` rows during the schedule run rather than rejecting them during the invoice run. Acceptance: demonstrate stale/surplus unbilled rows are reconciled cleanly before invoicing so valid tenant balances are not skipped.
- **PM-004** — Pending assessment — **Protect submitted invoice rows.** Never modify or delete `Lease Invoice Schedule` rows linked to a submitted Sales Invoice during cleanup or schedule runs. Acceptance: negative tests confirming cleanup/reconciliation leaves submitted-invoice rows untouched.
- **PM-005** — Pending assessment — **Mandatory `valid_from` on Lease Item.** Make `valid_from` mandatory on `Lease Item`; a single row per item and unit defaults to the lease start date. Acceptance: verify default assignment on single-row save and server-side validation error when missing on multi-row items.

### PR 2 — Server-side locking & retroactive correction
- **PM-006** — Pending assessment — **Server-side lock on past Lease Items.** Lock `Lease Item` rows on the server once `valid_from <= today + days_to_invoice_in_advance`. Acceptance: reject unauthorized edits to locked `Lease Item` rows server-side with clear validation errors.
- **PM-007** — Pending assessment — **Explicit correction action for retroactive changes.** Replace silent retroactive changes with an explicit correction action: adjust draft invoice, cancel and amend, or issue a credit/debit note in a closed period. Acceptance: demonstrate draft adjustment, cancel/amend and closed-period credit/debit note flows with accurate GL and schedule linkage.

### PR 3 — Lease-level due date configuration
- **PM-008** — Pending assessment — **Lease due day and basis.** Move invoice due date calculation from Global Defaults company to `rent_due_day` and `rent_due_basis` fields on `Lease`. Acceptance: verify due date calculation from `Lease` fields across billing cycles and clean migration from existing custom fields.

## Open policy and integration decisions

1. **Lock switch:** Is `use_valid_from_date` sufficient as the switch, or is a separate setting required?
2. **Due date fields:** Accept native `rent_due_day` and `rent_due_basis` fields on `Lease` (migrating custom fields into them)?
3. **`is_active` on `Lease Item`:** No PropMS code reads it — remove it or keep it?
4. **Posting date:** Can a backlog run post at the `service_period` start instead of today?
5. **Run length:** The long queue stops after 1500 seconds — should the run work in chunks or re-enqueue itself?
6. **Overlap check:** Should lease overlap validation compare per unit instead of per `Lease.property`?

## Release gates

Verify dependency metadata (`pyproject.toml`), Python/runtime compatibility, clean install and upgrade migration, positive/negative/permission tests for all schedule and correction invariants, and clean sync between `version-16-hotfix` and `version-15-hotfix`. No item is Verified without test evidence.
