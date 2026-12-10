# QA Test Scenarios — Regression Registry

Every bug found in this project must be recorded here, with the steps to reproduce and
the expected result, and must stay here after the fix as a regression scenario.

Rules:

- Add the entry **when the bug is found** (status: `open`).
- Add an automated regression test in the owning module when possible.
- After the fix and a successful QA run, set status to `passing` and fill in the test
  reference and date.
- Manual/UI-only scenarios stay in this file and are re-executed during QA.

## QA run

```bash
# Git Bash on Windows: keep MSYS from rewriting "/<module>" into a Windows path
MSYS_NO_PATHCONV=1 docker compose run --rm odoo odoo -d qa_<module> -i <module> \
  --test-enable --test-tags /<module> --stop-after-init --no-http --without-demo=1
```

Pass criteria: exit code `0`, `0 failed, 0 error(s)`, no `Traceback`.
See `AGENTS.md` for the full QA protocol (upgrade check on `RUKUN`, cleanup).

## Bug regression scenarios

| ID | Module | Found on | Scenario (steps) | Expected result | Status | Regression test | Verified on |
| --- | --- | --- | --- | --- | --- | --- | --- |
| QA-001 | `dana` | 2026-12-10 | Install module: `res.groups` record uses `category_id` (removed in Odoo 20) | Groups load; install succeeds | passing | install QA (`-i dana`) | 2026-12-10 |
| QA-002 | `dana` | 2026-12-10 | Install module: ACL file named `ir.model.access.csv` with legacy `perm_*` columns | ACLs and record-rule domains load from `ir.access.csv` (`operation`, `domain`) | passing | install QA (`-i dana`) | 2026-12-10 |
| QA-003 | `dana` | 2026-12-10 | Open Cash Requests search view: `<group expand="0" string="Group By">` | Search view validates; group-by filters work | passing | install QA + UI smoke | 2026-12-10 |
| QA-004 | `dana` | 2026-12-10 | Submit realization with a receipt: attachment created with `datas` | Attachment created with `raw`; realization accepted | passing | `test_full_flow_with_refund` | 2026-12-10 |
| QA-005 | `dana` | 2026-12-10 | Approve leader stage with several users in the finance/director groups | Activity assigned to the configured finance/director user, not to admin/root | passing | `test_director_step_toggle` | 2026-12-10 |

## Acceptance scenarios (automated)

| ID | Scenario | Expected result | Test |
| --- | --- | --- | --- |
| QA-A01 | Submit a draft request | Status `Waiting for Leader`; activity on the requester's manager | `test_submit_assigns_leader_activity` |
| QA-A02 | Company toggle "Require Director Approval" is off, leader approves | Status jumps to `Waiting for Finance Manager` | `test_director_step_toggle` |
| QA-A03 | Company toggle "Require Director Approval" is on, leader approves | Status `Waiting for Director`; director approval moves to finance manager | `test_director_step_toggle` |
| QA-A04 | Finance confirms the transfer | Advance entry posted: debit Employee Advance, credit Bank/Cash; status `Waiting for User Realization` | `test_full_flow_with_refund` |
| QA-A05 | Realization spent less than the advance | Settlement: debit Expense + debit Bank (refund), credit Employee Advance | `test_full_flow_with_refund` |
| QA-A06 | Realization spent more than the advance | Settlement: debit Expense, credit Employee Advance + credit Bank (reimbursement) | `test_settlement_reimburses_overrun` |
| QA-A07 | Close a settled request | Status `Done`; record cannot be modified or deleted | `test_done_request_is_locked` |
| QA-A08 | Submit realization without a receipt | Blocked with a validation error | `test_realization_requires_receipt` |
| QA-A09 | Leader rejects, requester resets | Status `Rejected` then `Draft`; rejection reason cleared | `test_reject_and_reset` |
| QA-A10 | Requester or another department's leader approves | Blocked with an access/user error | `test_requester_cannot_approve`, `test_leader_cannot_approve_other_department` |

## Entry template

Copy this block when a bug is found:

```markdown
### QA-000 — <short title>

- **Module:** `addons/custom/<module>`
- **Found on:** YYYY-MM-DD
- **Severity:** low / medium / high / critical
- **Preconditions:** <data, user, settings>

**Steps to reproduce**

1. ...
2. ...

**Expected result**
...

**Actual result (before fix)**
...

**Root cause**
...

**Fix**
<file / method changed — only inside `addons/custom/`>

**Regression test**
`addons/custom/<module>/tests/test_<name>.py::<TestClass>::<test_method>`
(or "manual scenario — re-run during QA")

**Status:** open | fixed (pending QA) | passing
```
