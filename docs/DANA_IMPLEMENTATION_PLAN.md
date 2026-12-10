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
| Department | Keep **`hr.department`** and add connectors. No dedicated department model, no analytic-account-as-master. |
| Budget / projections | **`om_account_budget`** (`account.budget`, `account.budget.line`) is the single dataset. No `dana.projection.*` tables. |
| Ledger | **Odoo native journal entries only.** No Accurate integration. |
| Cash-in | No cash-in projections. Cash-in itself is out of the first scope. |
| Dashboard | No dedicated dashboard. Use standard Odoo list/pivot/graph views. |
| BU / Site | Dropped from the first scope. Use `res.company` as the business unit; add BU/Site later only if needed. |
| Data migration | None needed (0 requests, 0 budgets). |
| Model name | Keep `dana.request` (user-facing label “Pengajuan Dana / FPD”). |

Earlier options (new dedicated department model, analytic accounts as department master,
`prisma_base` with BU + Department + Site) were **superseded** by the connector-only design.

---

## 4. Target architecture

### 4.1 Shared connector addon (proposed name: `prisma_department`)

Small, reusable module. Depends on `hr` and `account` only. **Does not depend on `dana`**, so
other custom addons can use it.

| Change | Details |
| --- | --- |
| `hr.department` | add `code`, `analytic_account_id` (→ `account.analytic.account`), `account_ids` (M2M `account.account`), `user_ids` (M2M `res.users`) |
| `account.account` | add `department_ids` (inverse of `account_ids`), `projection_lock` (boolean) |
| `res.users` | computed `department_ids` (departments where the user is a member, plus the user's employee department) and `analytic_account_ids` |
| Settings UI | Settings → Users & Companies → **Departments**, using `base.menu_users` and `hr.hr_department_tree_action`; inherit `hr.view_department_form` to show code / analytic account / COA accounts / user members |
| Security | `group_prisma_admin` for management; read access for internal users; menu visible to admins |
| Tests | department CRUD, analytic/COA links, user membership → computed ids, menu access |

**Why the analytic account:** `account.budget.line` already keys on
`analytic_account_id`. Giving each `hr.department` one analytic account is the native bridge;
no new budget model and no duplicate data.

### 4.2 Data flow

```
res.users ──membership──> hr.department ──analytic_account_id──> account.analytic.account
                                   │                                      │
                                   └──account_ids──> account.account      │
                                                                          │
account.budget.line: analytic_account_id = dept.analytic_account_id        │
                     position_id        = COA account's budget position   │
                     date_from/to       = month                            │
                     planned_amount     = budget for dept × COA × month ──┘
```

### 4.3 Budget access

- Add `ir.access` rows for Dana groups on `account.budget` / `account.budget.line`
  (`dana_user`: read; `dana_finance_manager` / `dana_finance_staff` / admin: read/write).
- Add `ir.rule` on `account.budget.line`:
  - Dana users: `[('analytic_account_id', 'in', user.analytic_account_ids)]`
  - Finance / admin: all.
- Count only budgets in state `confirm` / `validate` / `done` (draft/cancel excluded).
- Add a **Dana → Department Budget** menu on `account.budget.line` (list/pivot, grouped by
  department / account / month) so Dana users can see their department budget without
  accounting menus.
- Per-COA amounts: use one `account.budget.position` per COA account (the position maps the
  account). Alternative if this is too coarse: add `account_id` to `account.budget.line`
  (still the same dataset).

### 4.4 `dana` changes

- Depend on `prisma_department`.
- `dana.request.dept_id` = `hr.department` (selectable from the user's `department_ids`;
  default to the employee's department; validate membership).
- FPD line `account_id` domain = `dept.account_ids` (when set).
- Budget check `max_amount(account, date, dept)` resolves `dept.analytic_account_id` and reads
  `account.budget.line`.
- FPD record rule: `dept_id in user.department_ids` (plus the existing approval/role rules).
- Numbering: keep the current sequence for now, or switch to
  `dept.code + YYMM + NNN` — open item (Section 9).

---

## 5. Execution phases

### Phase 0a — Connector addon
- [ ] Create `addons/custom/prisma_department/` (manifest depends `hr`, `account`).
- [ ] Add fields on `hr.department`, `account.account`, `res.users`.
- [ ] Inherit `hr.view_department_form` / `hr.view_department_tree`; add the Settings menu.
- [ ] Security groups, ACLs, computed user links.
- [ ] Tests; fresh-DB QA; install on `RUKUN`.

### Phase 0b — Wire `dana` to the connector
- [ ] Add dependency; `dept_id` on `dana.request`; default + membership validation.
- [ ] Update `_get_leader_user` (employee `parent_id`, then `department.manager_id`).
- [ ] FPD record rule by `dept_id in user.department_ids`.
- [ ] Budget ACLs + rules + Department Budget menu.
- [ ] Tests.

### Phase 1 — FPD document rework (keep the 9-stage flow)
- [ ] `dana.request` header fields: `code`, `code_voucher`, `code_voucher_lrd`, `ket`,
  `transact_type`, `klasifikasi`, `bu_id`? (no BU — use company), `dept_id`, `req_date`,
  `processed_date`, `realization_date`, `lampiran_ids`, `bukti_transfer_ids`, `line_ids`,
  `history_ids`.
- [ ] `dana.request.line`: `account_id`, `site` (defer or Char), `amount`, `real_amount`
  (defaults to `amount`), `ket`, computed `source_amount`; update in place.
- [ ] Keep `amount_requested` / `amount_realized` as computed totals from lines so the
  existing JE logic/tests keep working; add `total_amount` / `total_real_amount` aliases.
- [ ] Numbering: per-month sequence; `BKK/...` on create, `JV/...` on realization; preserve
  user-entered `code_voucher`.
- [ ] `dana.status.history` rows on every transition.
- [ ] Settlement JE per line account; advance JE unchanged.
- [ ] Attachments: lampiran + bukti transfer.
- [ ] Views: Items / Lampiran / Bukti Transfer / History tabs; list/search updates.
- [ ] Tests: create as staff/leader, code/voucher, multi-line totals, full flow, both
  settlement directions, locking, attachments, reject/reset.

### Phase 2 — Budget engine
- [ ] `max_amount(account, date, dept) = projection − actual_out − adj_out + adj_in_period +
  adj_in_coa + additional`.
- [ ] Projection from `account.budget.line`; actual from `dana.request.line.real_amount`
  (counted statuses only; rejected/cancelled excluded); month = `processed_date or req_date`.
- [ ] `dana.adjustment` (+ history) and `dana.additional.limit` (+ history), mass approve.
- [ ] Server-side validation on create/edit/realization; edit add-back; LRD max rule; indexes.
- [ ] Tests: budget block, adjustment effect, additional limit, rejected exclusion.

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

# Connector module only
MSYS_NO_PATHCONV=1 docker compose run --rm odoo odoo -d qa_prisma -i prisma_department \
  --test-enable --test-tags /prisma_department --stop-after-init --no-http --without-demo=1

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

Install `prisma_department` before/with `dana` once Phase 0a exists.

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

- [ ] Connector module name (`prisma_department` proposed; alternatives: `department_access`,
  `custom_department`).
- [ ] FPD numbering: keep `DANA/%(year)s/00001` or switch to `dept.code + YYMM + NNN`.
- [ ] Budget position strategy: one `account.budget.position` per COA account, or add
  `account_id` to `account.budget.line`.
- [ ] UI labels: keep English or switch to Indonesian (spec Section 4/16).
- [ ] Keep `amount_requested` / `amount_realized` as computed totals from lines (recommended)
  or rename to `total_amount` / `total_real_amount`.
- [ ] Site on FPD lines: defer (Char or `prisma.site`) or add later.
- [ ] BU: use `res.company` for now; add a BU model only if multiple BUs per company are
  needed.
- [ ] `journaled` flag: not needed with the Odoo ledger; drop unless reporting requires it.

---

## 10. Definition of done — first delivery

- [ ] Connector addon installed and tested; departments linked to analytic accounts, COA
  accounts, and users; Settings menu works.
- [ ] `dana` wired to the connector; FPD dept scoping and budget access rules work.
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
4. Install `prisma_department` + `dana` on the fresh DB; run the QA commands.
5. Start with **Phase 0a — connector addon**.
6. Update this file whenever a decision changes.
