# PKAB — Implementation Plan (Laravel → Odoo 20 custom addons)

> **Purpose:** port the PKAB purchase-request and marketlist app into this Odoo 20 workspace
> as our own addons, following `AGENTS.md`.
> **Source project:** `/home/dhiki/Documents/Apps/pkab` (Laravel 13 API + Vue 2 SPA, MySQL 8)
> **Written:** 2026-12-19
> **Status:** plan only, no code written yet. Revised 2026-12-19: follows the `dana` rules;
> **OCA `purchase_request` + core `purchase`/`stock` are the main dataset**; WhatsApp removed
> from scope. Open decisions are in Section 7.

---

## 1. Non-negotiable project rules (from `AGENTS.md`)

1. Never modify Odoo core or vendor addons (`addons/odoomates`, `addons/oca-*`). Extend with
   `_inherit`, view `xpath`, `ir.config_parameter`.
2. Write code only in `addons/custom/<module>/`.
3. Every bug gets a scenario in `docs/qa/test-scenarios.md` before the fix, and every change
   gets the full QA run (throwaway DB install + tests, `RUKUN` upgrade, cleanup, record result).
4. No new external Python dependencies without discussion.
5. **Follow the `dana` rules** (Section 3.2): same org model, approval engine, security file
   format, status history and locking. Reuse ready-built addons (Section 3.1) and extend them
   only from `addons/custom/`; vendor code (including OCA `purchase_request`) is never edited.
6. Adding the OCA `purchase-workflow` repo is an infrastructure change (`docker-compose.yml`,
   `config/odoo.conf`, `.gitignore`), made once in Phase 0 because this plan requires it.

---

## 2. What PKAB is (analysis of the source)

PKAB is two separate workflows that share master data (BU, Department, Site, users, roles).

### 2.1 PKAB — purchase request (`pkab_items`, `items`, `status_histories`)

| Source table | Fields | Notes |
| --- | --- | --- |
| `pkab_items` (header) | `code` (unique), `req_date`, `status`, `ket` (note / reject reason), `user_id`, `bu_id`, `dept_id`, `site_id`, timestamps | Requester, BU, department, site |
| `items` (lines) | `name`, `merk` (brand), `spesifikasi` (long text), `qty` (string), `satuan` (unit), `pkab_id` | Free-text lines; no product master |
| `status_histories` | `pkab_id`, `status`, `user_id`, `created_at` | One row per transition |

**Status flow** (linear, one "Approve" button advances one step):

| Value | Label (ID) | Who acts (permission = status value) |
| --- | --- | --- |
| `leader_acc` | Menunggu Persetujuan Leader | Dept Head of the request's department |
| `purchasing_acc_1` | Pengajuan FPBD | Purchasing |
| `purchasing_acc_2` | Menunggu Dana | Purchasing |
| `purchasing_acc_3` | Proses Pembelian | Purchasing |
| `user_acc` | Menunggu konfirmasi penerimaan | Requester (User) |
| `selesai` | Selesai (done) | — |
| `cancel` | Dibatalkan (rejected, with reason in `ket`) | any approver at their stage |

Rules found in the code:

- **Code:** `<BU code><Dept code><YYMM><NNN>`, e.g. `RSSHRD2612004`. The `NNN` counter is
  **monthly and global across all BUs/departments**, then walks forward until unique.
- **Auto-complete:** a PKAB in `user_acc` for more than **3 days** goes to `selesai`
  (history user = admin). In Laravel this runs as a side effect of the list GET request.
- **Lines are editable on every approval** (approve submits the edited lines too).
- **Visibility:** Purchasing sees all PKABs except `leader_acc`/`selesai`/`cancel`; everyone
  else sees PKABs of the departments they belong to (`dept_user`, many-to-many).
  "Done" list = `selesai` + `cancel`.
- **Notifications on every status change** (`StatusHistoryActionObserver`):
  - Advance: notify users whose role holds the permission named like the new status **and**
    who belong to the PKAB's department, by email and/or WhatsApp per user flags
    (`notifable_email`, `notifable_wa`, `no_hp`). **WhatsApp is out of scope for Odoo**;
    notifications become activities and email only.
  - Cancel: notify the requester with the reason.
  - (Not ported) WhatsApp went through the Whacenter HTTP API (`/send` with `device_id`, `number`,
    `message`); message text links to the PKAB.

### 2.2 Marketlist — recurring food/supply orders (`marketlist_order`, `marketlist_order_item`)

| Source table | Fields | Notes |
| --- | --- | --- |
| `categories` | `name` | 5 rows: FRUIT, MEAT/POULTRY/SEAFOOD, VEGETABLE, SNACK, OTHER |
| `marketlist_items` | `name`, `category_id` | 568 catalogue items |
| `marketlist_order` | `code`, `event`, `status`, `bu_id`, `dept_id` (unused), `site_id`, `user_id` | Scoped by **BU** (`bu_user`), not department |
| `marketlist_order_item` | `item_id`, `required_date`, `qty` (int), `satuan`, `approved_qty`, `approved_date`, `notes` | Requested vs received |

**Status flow:**

| Value | Label | Action |
| --- | --- | --- |
| `purchasing_ml_1` | Menunggu Purchasing | Purchasing adjusts qty/unit, approves |
| `purchasing_ml_2` | Menunggu Barang dikirim | Purchasing adjusts qty/unit, marks sent |
| `user_acc` | Menunggu Konfirmasi User | User/Store keeper enters received qty + date per line; closes when complete |
| `selesai` | Selesai | — |
| `cancel` | Dibatalkan | — |

- Code: `<BU code><site code or "ML"><YYMM><NNN>` (counter from the last code of the month).
- Requester can still edit the header and all lines (`updateDataOnly`, delete-and-recreate).
- **Report:** PDF per BU + Site + date range, listing each marketlist (code, date, event,
  user, status) with its lines (item, required date, qty, unit). Cancelled ones excluded.
- No status history and no notifications for marketlists.

### 2.3 Master data and access

| Source | Rows | Notes |
| --- | --- | --- |
| `bus` (Business Unit) | 21 | `name`, `code` (PRI, PKU, RSS, OMS, ...) |
| `depts` | 71 | `name`, `code`, `bu_id` |
| `site` | 141 | `name`, `bu_id` (code column referenced in code but not in schema → always `ML`) |
| `users` | 110 | `username`, `email`, `no_hp`, notification flags; many-to-many to depts and BUs |
| `roles` | 7 | Admin, User, Purchasing, Dept Head, Marketlist_User, Store_Keeper (+ deleted Test) |
| `permissions` | ~57 | CRUD per entity + one permission per workflow status |

### 2.4 Production data volume (`backup_pkab.sql`)

| Entity | Rows | Status split |
| --- | --- | --- |
| PKAB headers | 5,148 | selesai 4,606 · cancel 374 · leader_acc 110 · purchasing 54 · user_acc 5 |
| PKAB lines | 13,529 | |
| Status history | 29,267 | |
| Marketlists | 9,944 | **user_acc 7,894** · selesai 1,976 · open 71 · cancel 4 |
| Marketlist lines | 158,922 | |

PKAB by BU prefix: RSS 3,635 · OMS 728 · PKU 295 · PRI 204 · others < 110.
Marketlist by BU: PKU 5,537 · RSS 2,921 · OMS 1,486.
Date range: 2023-06 → 2027-04 (some `req_date` values are in the future).

### 2.5 Source defects — do **not** port these

| # | Defect | Odoo design |
| --- | --- | --- |
| D1 | Data writes inside the list GET (qty/unit splitting, BU backfill, auto-complete) | Auto-complete becomes a daily `ir.cron`; qty/unit split is done once by the import |
| D2 | `rejectData` (PKAB) and marketlist `rejectData` / `approveData` / `destroy` check no permission | Every action checks the stage approver in Python, not only in the view |
| D3 | `qty` is a string on PKAB lines (`"22 pcs"`) | `Float` qty + unit Many2one |
| D4 | Marketlist has no history; 7,894 orders stuck in `user_acc` | Chatter tracking on `state`; optional auto-close cron (decision O5) |
| D5 | Code counters race (count + 1) | `ir.sequence` with monthly date ranges |
| D6 | Approvers can edit lines while approving with no trace | Line edits tracked in chatter; lines locked after `purchasing_acc_3` |
| D7 | Hard delete of requests | Only drafts can be deleted; others are cancelled |

---

## 3. Target design in Odoo

### 3.1 Main dataset: OCA `purchase_request` + core `purchase` / `stock`

Decision (2026-12-19): PKAB and Marketlist documents are **`purchase.request`** records
(OCA `purchase_request`), bought through core **`purchase`** and received through core
**`stock`**. Our modules only add the PKAB rules on top.

What `purchase_request` gives (read from the 19.0 code, same design in the 20.0 migration):

| Item | Content |
| --- | --- |
| Depends | `purchase_stock` → `purchase`, `stock`, `account` (all core) |
| `purchase.request` | `name` (sequence), `date_start`, `requested_by`, `assigned_to`, `description`, `company_id`, `picking_type_id` (receiving warehouse), `state`, `estimated_cost`, chatter, counts of RFQs/moves |
| States | `draft` → `to_approve` → `approved` → `in_progress` → `done`; `rejected` |
| `purchase.request.line` | `product_id` (optional on the request, **required to make an RFQ**), `name`, `specifications`, `product_qty`, `product_uom_id`, `date_required`, `supplier_id`, `estimated_cost`, `purchased_qty`, `qty_in_progress`, `qty_done`, `pending_qty_to_receive`, links to PO lines and stock moves |
| Wizard | "Create RFQ" from selected lines (groups lines into POs per vendor) |
| Stock link | Allocation of PO receipts back to request lines (`qty_done` = received) |
| Security | `group_purchase_request_user` (own requests), `group_purchase_request_manager` (all, approve/reject buttons) |

**Availability on Odoo 20 (checked 2026-12-19):**

- `purchase_request` is **not yet in the `20.0` branch** of `OCA/purchase-workflow`.
- Migration PR [OCA/purchase-workflow#3212](https://github.com/OCA/purchase-workflow/pull/3212)
  (`achrafelaffas:20.0-mig-purchase_request`) is open, CI green (Odoo + OCB tests), mergeable,
  under active review (last update 2026-12-18). Related: #3225 (alternative RFQs), #3303
  (`purchase_request_type`, draft).
- `purchase_request_department` and `purchase_request_tier_validation` have no 19.0/20.0
  version; we add department and approval ourselves (R1, R7).
- **Decision O12 (2026-12-19): wait for the merge.** No PR branch is vendored. Phase 0 starts
  only when `purchase_request` is in `OCA/purchase-workflow` `20.0`. Check with:
  `gh pr view 3212 -R OCA/purchase-workflow --json state,mergedAt`.

Other ready-built addons:

| Need | Addon | Verdict |
| --- | --- | --- |
| Leader approval | `om_approval` | **Use**, as `dana` does (gate `button_approved` / document-level flow) |
| Units | core `uom` (installed) | **Use** |
| Catalogue, categories | core `product` (installed) | **Use** — PKAB and Marketlist items become purchasable products |
| Sites | core `stock` warehouses | **Use** — a site is a `stock.warehouse` (O13) |
| Marketlist PDF | core QWeb | **Use** |
| Budget on purchases | `om_account_budget_purchase` | Optional later (links with `dana` budgets) |
| Excel exports | native export, `om_excel_reports` | Optional |
| `purchase_requisition`, `om_automation_studio` | — | No (tenders/blanket orders; second approval engine) |

### 3.2 The `dana` rules PKAB follows

| # | `dana` rule | How PKAB applies it |
| --- | --- | --- |
| R1 | Division = top-level `hr.department`; departments are its children | Each BU is a division in `PT RUKUN Sahabat Senior`; requests get `department_id` + stored `division_id` |
| R2 | Module-prefixed code on divisions only (`dana_code`) | `hr.department.pkab_code` (BU code). `dana` unchanged |
| R3 | `<division code>/YYMM/NNN`, one sequence per division, monthly | Override `purchase.request` naming: `<pkab_code>/YYMM/NNN` (PKAB) and `<pkab_code>/ML/YYMM/NNN` (Marketlist). Imported records keep legacy codes |
| R4 | Requester's department from `hr.employee` | Same, on `requested_by` |
| R5 | Approvers computed and stored on the document; recomputed on department changes | `approver_leader_id`, `approver_division_head_id` on `purchase.request` |
| R6 | Stage skipped when the approver is missing or is the requester | Leader approval skipped → straight to `approved` |
| R7 | `om_approval` flow per approval stage, approver = field on the document | Leader stage = `om_approval` flow on `purchase.request` (`to_approve` → `approved`) |
| R8 | Status history model | `pkab.status.history` (from/to stage, user, date); imported history kept |
| R9 | Activity for the next actor | Leader, then purchasing users, then requester |
| R10 | Done records locked | `done` / `rejected` requests locked (extends OCA's `is_editable`) |
| R11 | Privilege + groups, `ir.access.csv` with domains, company rule | PKAB groups **imply** OCA/core groups (3.5) |
| R12 | Scope by department / division / approver | Record rules added next to OCA's rules |

### 3.3 Mapping PKAB onto the dataset

**PKAB status → `purchase.request` state + PKAB stage** (a `pkab_stage` field keeps the
finer source steps; `state` stays OCA's so RFQ/receipt logic works unchanged):

| Source status | `state` (OCA) | `pkab_stage` (ours) | Action |
| --- | --- | --- | --- |
| — | `draft` | `draft` | requester edits |
| `leader_acc` | `to_approve` | `leader` | `om_approval` → leader approves (`button_approved`) |
| `purchasing_acc_1` (Pengajuan FPBD) | `approved` | `fpbd` | purchasing checks lines, sets products/vendors |
| `purchasing_acc_2` (Menunggu Dana) | `approved` | `funding` | waiting for funds (optional link to `dana`, O8) |
| `purchasing_acc_3` (Proses Pembelian) | `in_progress` | `buying` | "Create RFQ" → PO confirmed |
| `user_acc` (Menunggu konfirmasi penerimaan) | `in_progress` | `receiving` | receipt (`stock.picking`) validated; requester confirms |
| `selesai` | `done` | `done` | requester confirms, or auto-complete cron after 3 days |
| `cancel` | `rejected` | `rejected` | reject wizard with reason |

**Marketlist → `purchase.request` with `pkab_kind = 'marketlist'`:**

| Source status | `state` | `pkab_stage` | Notes |
| --- | --- | --- | --- |
| `purchasing_ml_1` | `approved` | `ml_purchasing` | no leader stage (source has none); purchasing adjusts qty/UoM |
| `purchasing_ml_2` | `in_progress` | `ml_sent` | RFQ/PO created and confirmed |
| `user_acc` | `in_progress` | `ml_receiving` | store keeper validates the receipt: received qty/date = stock move done qty/date |
| `selesai` | `done` | `done` | closed |
| `cancel` | `rejected` | `rejected` | |

**Master data:**

| PKAB | Odoo |
| --- | --- |
| BU | Division (`hr.department`, `pkab_code`) |
| Dept | Child `hr.department` |
| Site | `stock.warehouse` with `pkab_division_id`; request `picking_type_id` = the site's receipt type |
| PKAB item (free text: name, brand, spec) | `purchase.request.line`: `name`, `specifications`, new `pkab_brand`; `product_id` empty until purchasing picks/creates a product (required by the RFQ wizard) |
| Marketlist item + category | `product.product` (purchasable, consumable) in `product.category` "Marketlist / …" |
| Satuan | `uom.uom` |
| Required date | `purchase.request.line.date_required` |
| Received qty / date (marketlist) | from stock moves via OCA allocation (`qty_done`); manual override only for legacy imports |
| Status history | `pkab.status.history` + chatter |

### 3.4 Module layout

```
addons/oca-purchase-workflow/   # NEW vendor repo (read-only), only purchase_request is used
addons/custom/
  pkab/                 # extends purchase.request: division/department, stages, approvals, history, sites
  pkab_marketlist/      # marketlist kind, catalogue, report                      (depends: pkab)
  pkab/tools/import_pkab.py   # one-off migration script, run with `odoo shell`
```

- `pkab` depends: `purchase_request`, `hr`, `om_approval` (pulls `purchase`, `stock`, `account`).
- No dependency on `dana`; no change to `dana`.
- Extension only: `_inherit = "purchase.request"` / `"purchase.request.line"` / `"stock.warehouse"`
  / `"hr.department"`; views by `xpath`. The OCA code is never edited.

### 3.5 Models (extensions)

**`purchase.request`** (`_inherit`):

| Field | Notes |
| --- | --- |
| `pkab_kind` | `pkab` / `marketlist` |
| `pkab_stage` | table in 3.3; tracked; drives buttons |
| `department_id`, `division_id` (stored) | R1, R4 |
| `approver_leader_id`, `approver_division_head_id` | R5 |
| `pkab_reject_reason`, `pkab_event` (marketlist "event") | |
| `pkab_history_ids` | R8 |
| `pkab_receiving_date` | start of `receiving`; auto-complete cron |
| `legacy_id`, `legacy_code` | import |

Overrides: `create` (division sequence, R3), `button_to_approve` (compute approvers; skip
leader per R6; open the `om_approval` request), `button_approved` (only via the approval or a
skip), `button_rejected` (reason wizard), `button_done` (confirmation by requester / cron),
`write` lock (R10). New buttons for `fpbd → funding → buying` and the receipt confirmation.

**`purchase.request.line`**: `pkab_brand`; editable by purchasing until `buying`, tracked.

**`stock.warehouse`**: `pkab_division_id`. **`hr.department`**: `pkab_code`, sequence fields,
approver recompute on manager/parent change. **`res.users`**: `pkab_notify_email`.

**`pkab.status.history`**: `request_id`, `from_stage`, `to_stage`, `user_id`, `date`.

### 3.6 Security (R11, R12)

| PKAB group | Implies | Source role | Rights |
| --- | --- | --- | --- |
| `group_pkab_user` | `purchase_request.group_purchase_request_user` | User, Marketlist_User | create; read own |
| `group_pkab_leader` | `group_pkab_user` | Dept Head | + requests where they are an approver; approve/refuse via `om_approval` |
| `group_pkab_store_keeper` | `group_pkab_user`, `stock.group_stock_user` | Store_Keeper | marketlists of their division; validate receipts |
| `group_pkab_purchasing` | `purchase_request.group_purchase_request_manager`, `purchase.group_purchase_user`, `stock.group_stock_user` | Purchasing | all requests past the leader stage; RFQs/POs; stage buttons |
| `group_pkab_manager` | `group_pkab_purchasing` | Admin | sites, codes, settings |

Note: OCA's manager group shows Approve/Reject on every request; our view `xpath` hides them
for PKAB documents and the overridden methods check the approver (defect D2).

### 3.7 Views and menus

PKAB menu with actions on `purchase.request` filtered by `pkab_kind`: My Requests, To Approve,
Purchasing (by stage), Done & Rejected; Marketlist: Orders, To Receive, Report wizard (QWeb
PDF by division, site/warehouse, date range). Form: `xpath` adds department/division, stage
statusbar, brand, history tab. Indonesian labels via `i18n/id.po`.

### 3.8 Impact on `RUKUN`

**Done 2026-12-21:** `purchase`, `stock`, `purchase_stock` and `om_stock_barcode` are installed
on `RUKUN` (QA in `docs/qa/test-scenarios.md`; `dana` 75/75 green). One warehouse exists so far,
for PT RUKUN Sahabat Senior only. When `purchase_request` arrives it only adds its own models.

What this install brought to `RUKUN`:

- A default warehouse per company, stock locations, purchase/stock menus and access groups.
- Purchase journals and vendor-bill flows become available in Accounting next to `dana`'s
  journal entries; stock valuation stays periodic (manual) unless configured.
- `dana` tests must still pass after the install (run its QA in the same pass).
- Dry run on a copy of `RUKUN` before the real upgrade (Phase 0).

---

## 4. Data migration (`tools/import_pkab.py`)

Load `backup_pkab.sql` into a throwaway MySQL container, export to CSV, run in `odoo shell`
(`csv` only). Idempotent via `legacy_id` / XML ids `pkab_import.<table>_<id>`.

1. BUs → divisions (`RSS` → Corporate / Senior Living per mapping, O1; others new, `pkab_code`).
2. Depts → child departments; managers from the Dept Head role.
3. Sites → `stock.warehouse` (short code from the site, `pkab_division_id`) (O13).
4. Users → `res.users` + `hr.employee` in the main department; groups from roles; passwords not
   migrated (bcrypt not accepted by Odoo).
5. Units → `uom.uom`; split `"22 pcs"` quantities.
6. Categories + 568 marketlist items → `product.category` + `product.product`.
7. PKABs → `purchase.request` (`pkab_kind='pkab'`, legacy code as `name`, `state` + `pkab_stage`
   from 3.3), lines without product (free text), history rows. Context:
   `pkab_import=True, mail_notrack=True, mail_create_nolog=True, tracking_disable=True`.
8. Marketlists → `purchase.request` (`pkab_kind='marketlist'`), 159k lines in batches of 1,000.
   Historical received qty/date go to legacy fields on the line (no fake stock moves or POs).
9. Open documents only: create `om_approval` requests for `to_approve` ones; RFQs are made by
   purchasing after go-live.
10. Report: counts vs Section 2.4, skipped rows.

---

## 5. Phases and checklist

### Phase 0 — Infrastructure and spike
- [ ] **Gate:** PR #3212 merged into `OCA/purchase-workflow` `20.0` (O12). Until then nothing
      below starts.
- [ ] Clone `OCA/purchase-workflow` branch `20.0` to
      `addons/oca-purchase-workflow`; add it to `.gitignore`, the `odoo` volumes in
      `docker-compose.yml` (`/mnt/oca-purchase-workflow`) and `addons_path` in `config/odoo.conf`.
- [ ] Install `purchase_request` on a throwaway DB, run its own tests (`--test-tags /purchase_request`).
- [ ] Dry run: copy of `RUKUN` + install `purchase_request`; run `dana` tests; check logs.
- [ ] Spike: `om_approval` gating `button_approved` on `purchase.request`.
- [ ] PKAB scenario IDs in `docs/qa/test-scenarios.md`.

### Phase 1 — `pkab`
- [ ] Manifest (`20.0.1.0.0`, LGPL-3), groups implying OCA/core groups, `ir.access.csv`, rules.
- [ ] `hr.department` (`pkab_code`, sequences), `stock.warehouse` division, request/line extensions.
- [ ] Stages, approvers + skip, `om_approval` flow, reject wizard, lock, auto-complete cron, history.
- [ ] Activities + email to the next actor.
- [ ] Views by `xpath`, menus, translation. Tests. QA run (then `-i`/`-u` on `RUKUN`).

### Phase 2 — `pkab_marketlist`
- [ ] Marketlist kind, catalogue products, numbering, receipt-driven `ml_receiving` → `done`.
- [ ] Report wizard + QWeb PDF. Optional auto-close (O5). Tests. QA run.

### Phase 3 — Data migration
- [ ] Script; dry run on a throwaway DB; reconcile with Section 2.4; run on `RUKUN` after backup.

### Phase 4 — Cut-over
- [ ] Training; Laravel read-only; delta import; links updated.

---

## 6. Test plan (`TransactionCase` / `Form`, `post_install`, `-at_install`)

| ID | Scenario | Expected |
| --- | --- | --- |
| PKAB-T01 | Submit a PKAB (`button_to_approve`) | Name `<pkab_code>/YYMM/001`; `to_approve`/`leader`; `om_approval` request + activity for the department head |
| PKAB-T02 | Two divisions in one month | Separate counters |
| PKAB-T03 | Nested department | `division_id` = root |
| PKAB-T04 | No department manager | Leader = division head |
| PKAB-T05 | Requester is the leader | Leader skipped → `approved`/`fpbd` |
| PKAB-T06 | Leader approves | `approved`/`fpbd`; history row; purchasing activity |
| PKAB-T07 | Purchasing `fpbd → funding → buying`, creates RFQ (OCA wizard), confirms PO | `in_progress`/`buying`; PO linked to the lines |
| PKAB-T08 | Receipt validated | `receiving`; `qty_done` = received; requester activity |
| PKAB-T09 | Requester confirms | `done`; locked |
| PKAB-T10 | Cron, `receiving` older than 3 days | `done` |
| PKAB-T11 | Reject with reason at each stage | `rejected`; requester notified |
| PKAB-T12 | Another department's user / purchasing on `leader` stage | AccessError / refused |
| PKAB-T13 | RFQ wizard on a line without product | OCA error shown; purchasing must set a product |
| ML-T01 | Create marketlist | `<pkab_code>/ML/YYMM/001`; `approved`/`ml_purchasing` |
| ML-T02 | Purchasing adjusts qty, creates and confirms PO | `ml_sent` |
| ML-T03 | Store keeper validates a partial receipt, then the rest | `qty_done` per line; `done` when closed |
| ML-T04 | User of another division | Cannot see it |
| ML-T05 | Report wizard | PDF; cancelled excluded; filters respected |
| DANA-REG | `dana` test suite after installing `purchase_request` | All green |
| IMP-T01 | Import fixture twice | Same counts; states/stages mapped |

QA per `AGENTS.md`: `-i pkab,pkab_marketlist --test-tags /pkab,/pkab_marketlist,/dana` on
`qa_pkab`; `-u` on `RUKUN`; drop `qa_pkab`; record results.

---

## 7. Open decisions

| # | Question | Recommendation |
| --- | --- | --- |
| O13 | Site = one `stock.warehouse` per site (141 in the source, each with its own locations and receipt type), or one warehouse per division with sites as locations? | One warehouse per **in-use** site (sites with documents in the last 12 months); retired sites imported as archived warehouses. |
| O1 | RSS departments: Corporate vs Senior Living | Mapping table from the business. |
| O3 | Users in several departments | Main department only (R4). |
| O5 | 7,894 marketlists never closed | Import as-is; optional auto-close cron. |
| O6 | Import all history? | Yes, without fake POs or stock moves. |
| O7 | Vendors, prices, vendor bills | Now native through `purchase`; set up vendors and buyers before go-live. |
| O8 | Link `funding` stage to a `dana` cash request? | Later bridge. |

Settled: `dana` rules (codes on divisions, per-division numbering, same-person skip, no
division-head stage); WhatsApp removed (activities + email only); OCA `purchase_request` +
core `purchase`/`stock` as the dataset (former O10); wait for the OCA merge of
`purchase_request` into `20.0` before any install (former O12).
