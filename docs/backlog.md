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

No tasks registered yet. Do not treat the template below as an actual task.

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
