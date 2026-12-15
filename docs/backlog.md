# PropMS backlog

This file is the single source of truth for upcoming PropMS features. If a planned feature is not listed here, it is not planned. Update this file in the same pull request that starts, changes or finishes an item.

Items are in priority order. Each item records its status, target branch, scope and open questions. When an item ships, move it to **Done** with the PR numbers.

Status values: `Proposed` (not yet agreed), `Agreed` (scope accepted, not started), `In progress`, `Blocked`, `Done`.

**Branch flow:** every PR targets `version-16-hotfix` first. To bring a merged change to v15, add the label `backport-to-version-15-hotfix`. The Backport workflow (`.github/workflows/backport.yml`) then opens the v15 PR. If the cherry-pick conflicts, or the v15 code differs too much, open a separate PR against `version-15-hotfix` and link it from the v16 PR.

---

## 1. Lease invoicing: reconcile the schedule from lease items before invoicing

- **Status:** Proposed (open questions below)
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

Rows linked to a Sales Invoice or Sales Order are already protected from cleanup in `make_lease_invoice_schedule` on v16. The invariant below makes that a rule for every code path.

### Target model and invariants

- **Schedule key:** lease, item, unit and service period. At most one row per key.
- **Unbilled rows:** rate, qty and dates come from the lease item valid at the start of the service period. They are rewritten on every schedule run.
- **Billed rows:** a row linked to a submitted Sales Invoice or Sales Order is never changed or deleted.
- **Surplus rows:** unbilled rows that no longer match a lease item are removed by the schedule run.
- **`valid_from`:** mandatory when `use_valid_from_date` is on. If there is only one row per item and unit, it defaults to the lease start date.
- **Locking:** a lease item is locked on the server once `valid_from <= today + days_to_invoice_in_advance`. Later changes go through a new lease item row with a new `valid_from`.
- **Retroactive changes:** an explicit correction action that adjusts the draft invoice, cancels and amends the invoice, or raises a credit or debit note when the period is closed.

### Delivery

- **PR 1:** unit-aware schedule key, reconciling schedule run, invariant protecting billed rows, mandatory `valid_from` with a default.
- **PR 2:** server-side lock on past lease items, and the correction action for retroactive changes.
- **PR 3:** due date taken from the lease company, plus optional rent due day and due basis fields on Lease.
- **Follow-ups (small, can ship separately):** overlap check per unit, decision on `Lease Item.is_active`, chunked invoice run.

### Open questions

1. **Lock switch:** is `use_valid_from_date` enough to switch on the lock, or should it have its own setting?
2. **Due date fields:** should Lease get native `rent_due_day` and `rent_due_basis` fields (for example, calendar day or working day), with fallback to customer payment terms when they are empty?
3. **`is_active` on Lease Item:** remove it, or make the schedule and invoice runs respect it?
4. **Posting date:** when catching up a backlog, should the invoice be posted at the start of the service period or today? Should this be a setting?
5. **Run length:** should the invoice run work in fixed-size chunks or re-enqueue itself until done?
6. **Overlap check:** should it compare per unit instead of per `Lease.property`?

---

## Done

_Nothing yet._
