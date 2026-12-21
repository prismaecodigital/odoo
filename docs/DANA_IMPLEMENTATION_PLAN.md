# Dana FPD — Implementation Plan & Handoff

> **Purpose:** continue this project on a new OS / machine without losing context.
> **Repository:** `git@github.com:prismaecodigital/odoo.git` (private, branch `main`)
> **Last updated:** 2026-12-10
> **Source spec:** `docs/ODOO_ADDON_SPEC.md` (Laravel FPD app → Odoo 20)

---

## 1. Non-negotiable project rules

From `AGENTS.md`:

1. **Never modify Odoo 20 core or Community addons.**
   Core lives inside the `odoo:20` image at `/usr/lib/python3/dist-packages/odoo` and
   `/usr/lib/python3/dist-packages/odoo/addons`. Extend behaviour from our own modules.
2. **Only modify our own modules** under `addons/custom/`.
   `addons/odoomates`, `addons/oca-reporting`, `addons/oca-server-ux`,
   `addons/oca-server-brand` are read-only vendor code — extend via `_inherit`, never edit.
3. **Every bug gets a regression scenario** in `docs/qa/test-scenarios.md`, and **QA runs
   after every change** (fresh DB install + tests, then `RUKUN` upgrade).

---

## 2. Current state

### 2.1 Runtime

| Item | Value |
| --- | --- |
| Odoo | `odoo:20` image, `20.0-20261123` |
| PostgreSQL | `postgres:17` |
| Compose | `docker-compose.yml` at repo root |
| URL | `http://localhost:8069` |
| Database | `RUKUN` |
| Our addons (host → container) | `addons/custom` → `/mnt/extra-addons` |
| Vendor addons | `addons/odoomates`, `addons/oca-*` (read-only) |
| Config | `config/odoo.conf` (`addons_path` starts with `/mnt/extra-addons`) |

Installed relevant modules on `RUKUN`: `dana`, `hr`, `hr_skills`, `om_account_budget`,
`om_fiscal_year`. No OCA budget module is installed; the local OCA repos contain only
reporting/server-ux/server-brand modules (all on `20.0`).

### 2.2 Current `dana` addon

Location: `addons/custom/dana/` — version `20.0.1.1.0`, depends `account`, `hr`, `mail`.

Implemented:

- **9-stage workflow** (this is the approved flow; do not replace it with the spec's legacy
  `0–99` status codes):
  `draft → waiting_leader → waiting_director (company toggle) → waiting_finance_manager →
  waiting_finance_process → Confirm Transfer → waiting_user_realization →
  waiting_leader_realization → waiting_finance_settlement → done`
  plus `rejected` / `cancelled`.
- **Single amount per request**: `amount_requested`, `amount_realized`, computed `difference`
  (positive = refund to company, negative = reimbursement to employee).
- `requester_id` is `res.users`; `department_id` is computed from the requester's
  `hr.employee` (used for the approval chain).
- `director_required` is related to `res.company.dana_require_director` (boolean toggle).
- Activities auto-assigned to the leader / director / finance manager / finance staff.
- **Native Odoo journal entries** (Odoo is the ledger):
  - Confirm Transfer: `Dr Employee Advance / Cr Bank-Cash`.
  - Close: `Dr Expense` (realized), `Cr Employee Advance` (requested), variance to Bank.
- Receipts via `receipt_attachment_ids`; done records locked (`write`/`unlink` blocked).
- Security groups: `dana_user`, `dana_leader`, `dana_director`, `dana_finance_manager`,
  `dana_finance_staff`; domain-scoped permissions in `security/ir.access.csv`; multi-company
  restriction.
- Sequence: global `DANA/%(year)s/00001`.
- Tests: 10 `TransactionCase` tests, all passing (workflow, threshold toggle, both settlement
  directions, locking, receipts, rejection, access control).

Company configuration (Settings → Companies → Dana tab):
`dana_require_director`, default director / finance manager / finance staff users,
cash/bank journal, employee advance account, default expense account.

### 2.3 Data

`RUKUN` has **0 `dana.request` records** and **0 budgets**, so schema changes need no data
migration.

### 2.4 Git

- Private repo `git@github.com:prismaecodigital/odoo.git`, branch `main`.
- Vendor addon folders are gitignored (they are separate repos).
- `.gitattributes` enforces LF for the Linux VM.
- `config/odoo.conf` is committed (contains the DB password + admin hash). Keep the repo
  private; rotate secrets if it is ever shared.

---

## 3. Confirmed scope decisions

| Area | Decision |
| --- | --- |
| Workflow | Keep the existing **9-stage flow**; do **not** port the spec's `0–99` codes or shortcut transitions. |
| Department | Keep **`hr.department`**. No dedicated department model. Each department links to one analytic account (row below). |
| Budget / projections | **`om_account_budget`** (`account.budget`, `account.budget.line`) is the single dataset. No `dana.projection.*` tables. |
| Ledger | **Odoo native journal entries only.** No Accurate integration. |
| Cash-in | No cash-in projections. Cash-in itself is out of the first scope. |
| Dashboard | No dedicated dashboard. Use standard Odoo list/pivot/graph views. |
| BU / Site | Dropped from the first scope. Use `res.company` as the business unit; add BU/Site later only if needed. |
| Data migration | None needed (0 requests, 0 budgets). |
| Model name | Keep `dana.request` (user-facing label “Pengajuan Dana / FPD”). |
| Approval engine | **`om_approval` (Option B), implemented 2026-12-11:** one document-level approval request per stage, using one of five flows (`dana.approval_flow_leader`, `_division_head`, `_director`, `_finance_manager`, `_realization`) in `data/approval_flows.xml`. Each flow has one step whose approver is a field on the request, so the approver is set when the stage starts. `dana` keeps its own status list; `_on_approval_approved` / `_on_approval_refused` advance it. Finance staff actions (transfer, settlement) stay plain buttons. Installed on `RUKUN`. |
| Department | `analytic` plan “Department”, one analytic account per `hr.department`. Replaces the planned `prisma_department` module. |
| Org structure | Divisions are top-level `hr.department` nodes (own budget and P&L via a division analytic account). Departments are their children. Each department has one manager; a division head manages the division node. Divisions do **not** need separate companies (balance-sheet separation not required). |
| FPD approval chain | (1) Department manager of the requester's department, skipped if that is the requester; (2) Division head of the requester's division (fallback: the nearest manager above), skipped if that is the requester or already approved the request; (3) Director, **only for the Corporate division** (skipped when the same person already approved as division head); (4) Finance Manager (company); (5) Finance Staff (company). |
| Budget adjustment chain | Division head of the requester's division (skipped when the requester is the division head), then Director (company-wide, approves adjustments for every division). **Scope: inside one division only.** Adjustments never move budget between divisions. |

**Scenarios (business owner, Rukun):**
- Senior Living: Doni (staff) → Greg (dept head) → Nanny (division head) → Sisca (finance manager) → Leo (finance).
- Corporate: Susy (dept head) → John (division head and Director) → Sisca → Leo.
- Budget adjustment (Senior Living): Nanny (division head) → John (Director). Nanny's own stage is skipped.

**Approval design notes (Option B, to be validated):**
- Spike A (shell, rolled back) confirmed: a multi-step chain runs, steps can be skipped by a record domain (director toggle), refusal works, and the requester cannot approve their own step.
- Reading the `om_approval` code (not tested in Spike A) shows `_on_approval_approved` fires only when the *whole* request ends. Option B relies on *per-request* completion, so each stage's method runs on its own approval.
- Resolved: `om_approval` runs a button **as the requester** only for button flows. The stage flows are document-level (no button), so there is no `_run_button`; the approver is checked by `approval.request._check_approver` (the current user must be a line approver).
- **Department scope is required, not only role.** A leader of department A may approve only department A requests. Current code: record rule `ru` for leaders uses `department_id.manager_id.user_id` OR `child_of` the user's department, which also covers sub-departments. Action methods only check the group, so approval scope is not enforced in code. Confirmed: **requester and leader are department-limited**; director, finance manager and finance staff are company-wide. Open: how sub-departments are covered (see the chat). Core `hr.department.manager_id` is set per department, so one employee can manage several departments; no multi-leader list is needed.
- **Approval track (2026-12-11):** approval logic in `dana` reworked (department head, division head, director for Corporate only, finance manager, finance staff; same-person skip; department and division scope). Stages are wired to `om_approval` (see Section 5, "Approval track"). Realization verification is also an approval stage.
- **Spike B result (2026-12-11, rolled back):** department-tree resolution and the same-person skip work; one request per stage works; `_on_approval_approved` fires for a document-level request; a stage method run as the requester is blocked (`You are not allowed`); run as the approver it works. **Problem found:** the existing `action_approve_leader` moves to `waiting_director` (company toggle) instead of the division head, so the stage logic must change.
- Previous next step (done): Spike B — one stage (Leader approval on `action_submit`) end to end: request created, leader approves, the stage method runs as requester, and `dana` moves to `waiting_director`.

Earlier options (new dedicated department model, analytic accounts as department master,
`prisma_base` with BU + Department + Site) were **superseded** by the connector-only design.

---

## 4. Target architecture

No connector module. The decisions in Section 3 use the existing models directly:

| Concern | Model | How |
| --- | --- | --- |
| Department and division | `hr.department` | Divisions are top-level nodes; departments are children. Manager per node. |
| Department analytic tag | `account.analytic.account` in plan "Department" | One analytic account per `hr.department` (divisions too). Budget lines and P&L key on it. |
| Budget | `account.budget` / `account.budget.line` (`om_account_budget`) | `analytic_account_id` = department analytic account; `position_id` = account group. |
| Approvals | `approval.rule` / `approval.request` (`om_approval`) | One request per stage (Section 5, approval track). |
| Director flag | `hr.department.dana_requires_director` | Set on the Corporate division only. |

### 4.1 Data flow (budget engine, planned)

```
hr.department.analytic_account_id ──> account.budget.line.analytic_account_id
                                         │ planned_amount (budget for dept × account × month)
dana.request.line (real_amount, processed month, department)
   └─> actual_out per dept × account × month (counted statuses only)
max_amount = planned − actual_out − adjustments
```

### 4.2 `dana` changes still to do

- `dana.request` gets `department_id` from the requester's employee (done) and a matching analytic account.
- Budget check on create, edit and realization (Phase 2 below).
- Record rules by department and division (done).

---

## 5. Execution phases

## 5. Execution phases

### Approval track (current)

| Item | Status | Notes |
| --- | --- | --- |
| A1 Approval logic in `dana` | done 2026-12-11 | Stages: department head → division head → director (Corporate only) → finance manager → finance staff. Same-person skip. Department and division scope in record rules. Company-wide director toggle removed; per-department `dana_requires_director` flag added. Stage `waiting_division_head` added. |
| A2 Wire each approval stage to `om_approval` | done 2026-12-11 | Five document-level flows, one step each, approver from a field on the request. Approve/Refuse buttons show only to the current approver. Dana's Reject cancels the open stage. Tests: 23/23 on `qa_dana`; upgraded `RUKUN`. |
| A3 Dummy users for manual testing | done 2026-12-11 | `tools/seed_test_data.py` (idempotent). Nine users, one role each. |
| A4 Budget adjustment chain | done 2026-12-11 | `dana.budget.adjustment` moves planned budget from one department to another inside one division, for one expense account and period. Chain: division head (skipped if requester), then Director (all divisions). Approved adjustments are added to the budget the submit check uses. Tests: 31/31 on `qa_dana`; RUKUN upgraded. Not yet: adjustments on the expense side of an existing request, and the "additional limit" from the spec. |

Note: Phases 0–2 below are the department and budget work. The approval track above is separate, so approval wiring is not Phase 2.


### Phase 0 — Department and budget data (replaces the connector addon) — done 2026-12-11
- [x] Analytic plan "Department", one account per `hr.department` (divisions included), created on department create; renamed with the department.
- [x] Migration `20.0.1.4.0` backfilled the existing departments on `RUKUN`.
- [x] Budget lines filter by the department analytic account (verified by the budget tests).

### Phase 1 — FPD document rework (keep the 9-stage flow)

**Slice 1 — done 2026-12-11:** `dana.request.line` (description, expense account, amount, realized amount). Request totals are sums of items. Budget check per item account; settlement posts one debit per item account. Tests 32/32; RUKUN upgraded (0 requests, no data migration).

**Slice 2 — done 2026-12-11 (completes Phase 1 except site):** `code_voucher` (BKK, generated on create when blank, typed value kept, per-month sequence, no BU segment); `code_voucher_lrd` (JV, generated when the realization is approved); `transact_type` (CASH/TRANSFER) and `klasifikasi` (the five spec values); `lampiran_ids` (supporting documents) and `bukti_transfer_ids` (transfer proof); `dana.status.history` written on every status change, shown in the History tab. Tests 34/34; RUKUN upgraded to 20.0.1.7.0.

**Deferred:** site on items (spec field, no decision yet); the computed `source_amount` on items (not used by any rule yet).

- [x] `dana.request` header fields: `code`, `code_voucher`, `code_voucher_lrd`, `ket`,
  `transact_type`, `klasifikasi`, `bu_id`? (no BU — use company), `dept_id`, `req_date`,
  `processed_date`, `realization_date`, `lampiran_ids`, `bukti_transfer_ids`, `line_ids`,
  `history_ids`.
- [x] `dana.request.line`: `account_id`, `site` (defer or Char), `amount`, `real_amount`
  (defaults to `amount`), `ket`, computed `source_amount`; update in place.
- [x] Keep `amount_requested` / `amount_realized` as computed totals from lines so the
  existing JE logic/tests keep working. (Aliases `total_amount` / `total_real_amount` dropped: not needed.)
- [x] Numbering: per-month sequence; `BKK/...` on create, `JV/...` on realization; preserve
  user-entered `code_voucher`.
- [x] `dana.status.history` rows on every transition.
- [x] Settlement JE per line account; advance JE unchanged.
- [x] Attachments: lampiran + bukti transfer.
- [x] Views: Items / Lampiran / Bukti Transfer / History tabs. (List/search updates not done.)
- [x] Tests: code/voucher, multi-line totals, full flow, settlement directions, locking, attachments, reject/reset.

### Phase 2 — Budget engine — first version done 2026-12-11
- [x] Submit check: requested amount ≤ planned (department analytic account × expense account × period) − committed (requests not draft/rejected/cancelled, same department, account and period).
- [x] No covering budget line → blocked. Department without an analytic account → blocked.
- [x] Realization check: realized amount per account must fit the same budget (other requests counted as before). Edits: items are fixed once the request leaves draft; only realized amounts change during realization.
- [x] Additional limit (`dana.additional.limit`): Director approval only; approved limits for the department, account and month add to the budget. Tests 38/38; RUKUN at 20.0.1.9.0.
- [x] Realized requests count at real amount in the budget check (requested amount until realization). Tests 39/39; RUKUN at 20.0.1.10.0.
- [x] Per-line checks on submit and realization (Phase 1 item model exists).
- [x] Budget-line projection vs. actuals shown on each item: planned budget and budget left (same numbers the submit check uses). Tests 40/40; RUKUN at 20.0.1.11.0.
- [x] Budget month basis: processed date when set, otherwise request date (`budget_date`). Tests 41/41; RUKUN at 20.0.1.12.0.
- [x] Realized amount per COA may not exceed the requested amount for that COA (decided 2026-12-13; applies to all COAs).
- [x] Dana codes on RUKUN: set on the two divisions from the org sheet (RSS Corporate, RSL Senior Living). Numbering is per division, so departments carry no code.
- [x] Budget per COA: one budget position per COA; the seed budgets five COAs (Phone & Internet, Water/Electricity/Gas, Office Supplies, Maintenance, Shipping) for every active department, plus the default expense account. Test QA-A41 covers a COA over budget. Tests 44/44; RUKUN at 20.0.1.17.0.
- [x] Request form rules (2026-12-14): requester locked to the creator; request date not before today (date picker and server); processed date only for Finance; department and division head hidden; director flag hidden (set per division); bank details removed from the request form. Tests 47/47; RUKUN at 20.0.1.18.0.
- [x] Item COAs limited to the requester's department budget (budget date). Test QA-A45. Tests 48/48; RUKUN at 20.0.1.19.0.
- [x] Classification (klasifikasi) removed from the voucher. Requesters can create and submit without journal access (default journal looked up with elevated rights). Test QA-A46. Tests 49/49; RUKUN at 20.0.1.20.0.
- [x] Request form: Reject button removed (Refuse, shown to the current approver only, covers rejection); requester, department and approver are not links. Test QA-A47. Tests 50/50; RUKUN at 20.0.1.21.0.
- [x] Finance processing: finance fills the processed date; Process opens a popup asking whether the request needs realization. Yes: cash advance, then realization. No: payment posted and the request is done. Tests QA-A48 to QA-A50. The finance process date was dropped in favour of the processed date. Submit Realization only for the requester and their department head (QA-A51). Cancel button removed (Reject covers it, QA-A52). Request list opens on Active (done and rejected hidden, QA-A53). Budget adjustments are COA-to-COA inside one department; adjustments and limits are for department heads and up, with the requester fixed to the user and departments and accounts limited to the user (QA-A54 to QA-A56). Finance manager and staff view adjustments and limits only (QA-A57). Difference is shown while the requester realizes (QA-A58). The requester can enter realized amounts in the item list (QA-A59). Realized spend may exceed the requested amount; the budget check per account and period still applies (QA-A60). A refused realization goes back one step to the requester; refusals in earlier stages still reject (QA-A61). Realization: the requester changes item name and account, adds and removes items (at least one stays), and zero realization needs no receipt (QA-A62, QA-A63). The department head can process realization on behalf of the requester (QA-A64). Messages show amounts in currency format (QA-A65). Tests 71/71; RUKUN at 20.0.1.32.0.
- [x] RUKUN seeded with the real org (tools/seed_test_data.py): Director Emir, Ryan Tejo as Senior Living head, departments per the sheet. The first dummy seed is archived. Administration and ICT (not in the sheet) are archived. Senior Care stays active as a test department.
- [ ] `max_amount(account, date, dept) = projection − actual_out − adj_out + adj_in_period +
  adj_in_coa + additional`.
- [x] Projection from `account.budget.line`; actual from `dana.request.line.real_amount` once realized, requested amount before that (rejected/cancelled excluded). Month = request date (`processed_date` not used yet).
- [x] `dana.budget.adjustment` and `dana.additional.limit`, each with Director/division-head approval through om_approval. (Chatter history, no mass approve.)
- [x] Server-side validation on create/edit/realization; edit add-back; LRD max rule; indexes (request date, budget date, expense account). Search filters for waiting realization/settlement and grouping by budget month.
- [x] Tests: budget block, adjustment effect, additional limit, rejected exclusion, realized counting.

### Deferred / dropped
- Deferred: cash-in CRUD, weekly cashflow, calendar, email/WhatsApp notifications.
- **Dropped:** Accurate integration, dashboard, cash-in projections, BU/Site, `dana.dompet`,
  `dana.partner`.

---

## 6. QA protocol

Run from the repo root.

```bash
# Fresh install + module tests (Git Bash on Windows needs MSYS_NO_PATHCONV=1)
MSYS_NO_PATHCONV=1 docker compose run --rm odoo odoo -d qa_dana -i dana \
  --test-enable --test-tags /dana --stop-after-init --no-http --without-demo=1

# Upgrade the real database (server stopped)
docker compose stop odoo
docker compose run --rm odoo odoo -d RUKUN -u dana --stop-after-init --no-http
docker compose start odoo

# Drop a throwaway QA database
docker exec -e PGPASSWORD=odoo odoo-db-1 psql -U odoo -d postgres \
  -c 'DROP DATABASE IF EXISTS qa_dana WITH (FORCE);'
```

Pass criteria: exit code `0`, log contains `0 failed, 0 error(s)`, no `Traceback`.
Record every bug/scenario in `docs/qa/test-scenarios.md`.

---

## 7. Setup on a new OS

### 7.1 Docker

Install Docker Engine + Compose plugin (Linux) or Docker Desktop (Windows/macOS).

### 7.2 Clone the project

```bash
git clone git@github.com:prismaecodigital/odoo.git /opt/odoo
cd /opt/odoo
```

Vendor addons are **not** in this repo. Either clone them (read-only):

```bash
git clone -b 20.0 https://github.com/odoomates/odooapps.git addons/odoomates
git clone -b 20.0 https://github.com/OCA/reporting-engine.git addons/oca-reporting
git clone -b 20.0 https://github.com/OCA/server-ux.git addons/oca-server-ux
git clone -b 20.0 https://github.com/OCA/server-brand.git addons/oca-server-brand
```

…or remove their volumes from `docker-compose.yml` and trim `addons_path` in
`config/odoo.conf` to `/mnt/extra-addons`.

### 7.3 Start and install

```bash
docker compose up -d
```

Open `http://<host>:8069`, create the database, then:

- **Apps → Update Apps List → Dana → Install** (installs `hr` too), or
- CLI on a fresh DB:

```bash
docker compose stop odoo
docker compose run --rm odoo odoo -d <dbname> -i dana --stop-after-init
docker compose start odoo
```


### 7.4 Update workflow

```bash
git pull
# Python-only change:
docker compose restart odoo
# manifest / XML / model change:
docker compose stop odoo
docker compose run --rm odoo odoo -d <dbname> -u dana --stop-after-init
docker compose start odoo
```

New addon: `git pull` → restart → Apps → Update Apps List → Install.

### 7.5 Linux notes

- Container runs as uid `101` (`odoo`); ensure files are readable:
  `chmod -R a+rX addons/custom`.
- SELinux (RHEL/CentOS): append `:z` to bind mounts.
- Behind a reverse proxy, add `proxy_mode = True` to `config/odoo.conf`.
- Change the DB password (`POSTGRES_PASSWORD` + `db_password`) before exposing the VM.
- Back up the DB (`pg_dump`) and the `odoo-web-data` volume (filestore).

---

## 8. Odoo 20 API notes (learned during the build)

These caused real failures and are easy to hit again:

- `res.groups` no longer has `category_id`; use `privilege_id` → `res.groups.privilege`
  (which has `category_id`).
- ACLs and record rules are unified in **`ir.access`**. CSV file must be named
  `ir.access.csv` with columns `id,name,model_id,group_id/id,operation,domain`; record rules
  are rows with an empty `group_id` (global restriction) or a `group_id` (permission with a
  domain).
- Search views: `<group>` no longer accepts `expand` or `string` attributes.
- `ir.attachment` no longer has `datas`; use `raw` (bytes).
- `res.users` uses `group_ids` (not `groups_id`).
- `hr.employee` is `_inherits` `hr.version`; department/job fields are delegated. Regular
  users cannot read `hr.employee`; use `hr.employee.public` or `sudo()` for internal lookups.
- `account.account.code` is company-dependent (`company_ids`); create accounts with `code`
  and `account_type`.
- `om_account_budget` models: `account.budget`, `account.budget.line`,
  `account.budget.position` (position has `account_ids`; line has `analytic_account_id`,
  `position_id`, `date_from`, `date_to`, `planned_amount`, `budget_type`).
- Server CLI: `--without-demo=1` (not `all`); `--test-tags /module`; on Windows Git Bash
  prefix `MSYS_NO_PATHCONV=1` or `/module` becomes a Windows path.
- Form views: `<chatter/>`; `statusbar_visible` works on selection fields.

---

## 9. Open items

- [x] FPD numbering: `dept code/YYMM/NNN`, e.g. `RSL/2612/001` (decided 2026-12-13; per department and month). Each department needs a Dana code.
- [ ] Budget position strategy: one `account.budget.position` per COA account, or add
  `account_id` to `account.budget.line`.
- [ ] UI labels: keep English or switch to Indonesian (spec Section 4/16).
- [ ] Keep `amount_requested` / `amount_realized` as computed totals from lines (recommended)
  or rename to `total_amount` / `total_real_amount`.
- [x] Site on FPD lines: not needed. Site means division, which the model already covers.
- [ ] BU: use `res.company` for now; add a BU model only if multiple BUs per company are
  needed.
- [ ] `journaled` flag: not needed with the Odoo ledger; drop unless reporting requires it.

---

## 10. Definition of done — first delivery

- [ ] Department analytic accounts exist for every department and division.
- [ ] FPD dept scoping and budget access rules work.
- [ ] FPD supports multiple lines, code/voucher numbering, attachments, status history, and
  per-line settlement JEs; 9-stage flow unchanged.
- [ ] Budget engine reads `account.budget.line` only; adjustments and additional limits
  affect the max amount; server-side validation.
- [ ] QA green on a fresh DB; `RUKUN` upgrade clean; regression registry updated.
- [ ] No Odoo core or vendor files modified.

---

## 11. Resume checklist (new OS)

1. Clone the repo and vendor addons (Section 7).
2. `docker compose up -d`; create a fresh DB.
3. Read `AGENTS.md` and this file.
4. Install `dana` (with `om_approval`) on the fresh DB; run the QA commands.
5. Start with **Phase 0 — department and budget data**, then Phase 2.
6. Update this file whenever a decision changes.
