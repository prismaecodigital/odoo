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

**Decision 2026-12-21 (supersedes O12): own model.** The team will not wait for PR #3212.
`pkab` defines its own `pkab.request` (not `_inherit` of `purchase.request`) and uses core
`purchase` / `stock` for RFQ, receipt and stock, `om_approval` for the department head stage.
Sections 3.3–3.6 describe the target; 3.10 lists what is built and what is not yet.

Other ready-built addons:

| Need | Addon | Verdict |
| --- | --- | --- |
| Leader approval | `om_approval` | **Use**, as `dana` does (gate `button_approved` / document-level flow) |
| Units | core `uom` (installed) | **Use** |
| Catalogue, categories | core `product` (installed) | **Use** — PKAB and Marketlist items become purchasable products |
| Sites | core `stock` warehouse (one, general) | **Use** the warehouse for stock; no site model: the division is the cost tag (C4) |
| Marketlist PDF | core QWeb | **Use** |
| Budget on purchases | `om_account_budget_purchase` | Optional later (links with `dana` budgets) |
| Excel exports | native export, `om_excel_reports` | Optional |
| `purchase_requisition`, `om_automation_studio` | — | No (tenders/blanket orders; second approval engine) |

### 3.2 The `dana` rules PKAB follows

| # | `dana` rule | How PKAB applies it |
| --- | --- | --- |
| R1 | Division = top-level `hr.department`; departments are its children | Divisions of `PT RUKUN Sahabat Senior` (Corporate, Senior Living), shared with `dana`; requests get `department_id` + stored `division_id`. BUs are not divisions (3.12) |
| R2 | Module-prefixed code on divisions only (`dana_code`) | `hr.department.pkab_code` (same codes as `dana`: `RSS`, `RSL`). `dana` unchanged |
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
| `purchasing_acc_2` (Menunggu Dana) | `approved` | `funding` | waiting for **money**: mandatory stage; purchasing informs the requester (activity + email) and cannot skip it; optional link to `dana` (O8) |
| `purchasing_acc_3` (Proses Pembelian) | `in_progress` | `buying` | "Create RFQ" → PO confirmed; the PO takes the request's receiving picking type and analytic distribution |
| `user_acc` (Menunggu konfirmasi penerimaan) | `in_progress` | `receiving` | waiting for **goods**, separate notice from `funding`; receipt (`stock.picking`) validated; requester confirms |
| `selesai` | `done` | `done` | requester confirms, or auto-complete cron after 3 days |
| `cancel` | `rejected` | `rejected` | reject wizard with reason |

**Marketlist → `purchase.request` with `request_type = 'marketlist'`:**

| Source status | `state` | `pkab_stage` | Notes |
| --- | --- | --- | --- |
| `purchasing_ml_1` | `approved` | `ml_purchasing` | no leader stage (source has none); purchasing adjusts qty/UoM |
| `purchasing_ml_2` | `in_progress` | `ml_sent` | RFQ/PO created and confirmed |
| `user_acc` | `in_progress` | `ml_receiving` | receipt validated with `om_stock_barcode` (receiving QA); `done` when nothing is left to receive, a partial receipt stays here; received qty/date = stock move done qty/date |
| `selesai` | `done` | `done` | closed |
| `cancel` | `rejected` | `rejected` | |

**Master data:**

| PKAB | Odoo |
| --- | --- |
| BU | `res.company`; only `RSS` is used (3.12) |
| Dept | Existing `hr.department` (map in section 4) |
| Site | Not modelled (2026-12-21). The division is the cost tag; the warehouse is one general `stock.warehouse` |
| PKAB item (free text: name, brand, spec) | `purchase.request.line`: `name`, `specifications`, `pkab_brand`; `product_id` = one non-storable generic product (`PKAB non-stock item`) per UoM category, used only on the RFQ line; the free text is the line name |
| Marketlist item + category | Stock product (`product.product`) from the stock product list; marketlist lines pick from it. PKAB does not create products |
| Satuan | Core `uom.uom` and `uom.category` (shared with stock); free-text PKAB units are mapped to them |
| Required date | `purchase.request.line.date_required` |
| Received qty / date (marketlist) | from stock moves via OCA allocation (`qty_done`); manual override only for legacy imports |
| Status history | `pkab.status.history` + chatter |

### 3.4 Module layout

```
addons/oca-purchase-workflow/   # NEW vendor repo (read-only), only purchase_request is used
addons/custom/
  pkab/                 # own pkab.request model: division/department, stages, approvals, history
  pkab_marketlist/      # marketlist kind, catalogue, report                      (depends: pkab)
  pkab/tools/import_pkab.py   # one-off migration script, run with `odoo shell`
```

- `pkab` depends: `purchase_request`, `hr`, `om_approval` (pulls `purchase`, `stock`, `account`).
- No dependency on `dana`; no change to `dana`.
- Own model, not an extension: `pkab.request` / `pkab.request.line` (decision 2026-12-21, see 3.10)
  / `"hr.department"`; views by `xpath`. The OCA code is never edited.

### 3.5 Models (extensions)

**`purchase.request`** (`_inherit`):

| Field | Notes |
| --- | --- |
| `request_type` | `item_request` (label "Items") / `marketlist` (label "Marketlist") |
| `pkab_stage` | table in 3.3; tracked; drives buttons |
| `department_id`, `division_id` (stored) | R1, R4 |
| `analytic_distribution` | Cost of goods per division in accounting; copied to PO lines (planned) |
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

**`stock.warehouse`**: no change (one general warehouse). Sites are not modelled. **`hr.department`**: `pkab_code`, sequence fields,
approver recompute on manager/parent change. **`res.users`**: `pkab_notify_email`.

**`pkab.status.history`**: `request_id`, `from_stage`, `to_stage`, `user_id`, `date`.

### 3.6 Security (R11, R12)

| PKAB group | Implies | Source role | Rights |
| --- | --- | --- | --- |
| `group_pkab_user` | `purchase_request.group_purchase_request_user` | User, Marketlist_User | create; read own |
| `group_pkab_leader` | `group_pkab_user` | Dept Head | + requests where they are an approver; approve/refuse via `om_approval` |
| `group_pkab_store_keeper` | `group_pkab_user`, `stock.group_stock_user` | Store_Keeper | marketlists of their division; validate receipts |
| `group_pkab_purchasing` | `purchase_request.group_purchase_request_manager`, `purchase.group_purchase_user`, `stock.group_stock_user` | Purchasing | all requests past the leader stage; RFQs/POs; stage buttons; informs the requester at `funding`, cannot skip it (checked in server methods) |
| `group_pkab_manager` | `group_pkab_purchasing` | Admin | codes, settings |

Note: core `purchase.group_purchase_manager` is **not** granted (it can approve POs on its own). OCA's manager group shows Approve/Reject on every request; our view `xpath` hides them
for PKAB documents and the overridden methods check the approver (defect D2).

### 3.7 Views and menus

PKAB menu with actions on `purchase.request` filtered by `request_type`: My Requests, To Approve,
Purchasing (by stage), Done & Rejected; Marketlist: Orders, To Receive, Report wizard (QWeb
PDF by division, date range). Form: `xpath` adds department/division, stage
statusbar, brand, history tab. Indonesian labels via `i18n/id.po`.

### 3.8 Impact on `RUKUN`

**Done 2026-12-21:** `purchase`, `stock`, `purchase_stock` and `om_stock_barcode` are installed
on `RUKUN` (QA in `docs/qa/test-scenarios.md`; `dana` 75/75 green). One warehouse exists so far,
for PT RUKUN Sahabat Senior only. PT RUKUN Pendamping Senior is out of scope: all PKAB and marketlist records go to Sahabat. When `purchase_request` arrives it only adds its own models.

What this install brought to `RUKUN`:

- A default warehouse per company, stock locations, purchase/stock menus and access groups.
- Purchase journals and vendor-bill flows become available in Accounting next to `dana`'s
  journal entries; stock valuation stays periodic (manual) unless configured.
- `dana` tests must still pass after the install (run its QA in the same pass).
- Dry run on a copy of `RUKUN` before the real upgrade (Phase 0).

---

### 3.9 Conflicts with core `purchase` / `stock` (resolved 2026-12-21)

| # | Conflict | Resolution |
| --- | --- | --- |
| C1 | Core two-step PO approval (`po_double_validation`, threshold 5,000) adds a money gate on top of PKAB | Company `one_step`; the PKAB `funding` stage is the only money approval |
| C2 | A PO's receiving picking type defaults to the company's first incoming type | The PO takes the request's `picking_type_id` (the one general warehouse) |
| C3 | A company without a warehouse cannot create a PO | Pendamping out of scope; all records in PT RUKUN Sahabat Senior |
| C4 | Sites as warehouses (locations, routes, picking types each) | No site model; the division is the cost tag; one general warehouse |
| C5 | A PO line needs a product; PKAB items are free text | Non-storable generic product per UoM category on the RFQ line, free text as its name; marketlist items are stock products |
| C6 | A PO line's UoM must match its product's category | Core `uom` categories (shared with stock); free-text units mapped during import |
| C7 | Barcode receipts call `picking.button_validate()` and bypass a request-button hook | PKAB updates hook into `stock.picking.button_validate`; marketlist `done` on a validated receipt |
| C8 | Core `purchase.group_purchase_manager` can approve POs | Not granted to PKAB; server methods check the stage |
| C9 | Two numbering schemes in one list | New codes only; legacy code kept in `legacy_code` |
| C10 | OCA may recompute `state` from receipts | Verify against the 20.0 code after the merge; a PKAB receipt must not skip the requester's confirmation |
| C11 | Core RFQ reminders and date activities | Turned off; the PKAB activities are the only ones |

---

### 3.10 Build status (2026-12-25)

Built in `addons/custom/pkab` (version `20.0.1.6.0`, installed on RUKUN). Tests: 44 green on
a fresh `qa_pkab` install (includes the O15 accounting tests).

- `pkab.request` (`request_type` `item_request` / `marketlist`) with stages
  `draft → leader → fpbd → funding → buying → receiving → done`, plus `rejected`.
  Numbers per division: `<pkab_code>/YYMM/NNN` (`hr.department.pkab_code`, one `ir.sequence` each).
- Department head approval through `om_approval` (flow `pkab.approval_flow_leader`); same person or
  no head → stage skipped (R6).
- `funding` is a mandatory stage; purchasing cannot jump to `buying` (decision 8). Reject needs a reason
  (button and field on the form; no separate wizard).
- Items (`pkab.request.line`): free text; RFQ lines use the generic `PKAB-NS-<uom root>` product per unit
  family (C5). Odoo 20 has no UoM categories: units belong to a family under the same reference unit.
  Purchasing enters a unit price per item (values the stock and the asset).
- Accounting treatment per line (O15): product setting (asset type decides), expense, or asset. Only the
  accounting manager group can override. The vendor bill line takes the asset category or expense account.
- Purchasing creates and confirms one RFQ per request; a receipt validated (including via
  `om_stock_barcode`, which calls `button_validate`) moves the request to `receiving` when every item is
  fully received; the requester confirms → `done`.
- Security: groups `pkab.group_pkab_user / leader / purchasing / manager`; record access in `ir.access.csv`.
- Sites: removed (2026-12-21). The division is the cost tag.
- Items are written by the requester in the draft only; after submission only purchasing changes them, until buying.
- A cancelled order frees its items for a new RFQ. A receipt without backorder settles the missing rest, so the
  request moves on.
- Menus: Requests, Marketlists, To Approve (heads), Purchasing (review, funds and buying, both kinds), Marketlist Report.
- Activities are created for the next actor (`_notify`) and mailed by Odoo; a daily job closes receipts not
  confirmed within 3 days.

Marketlist (`addons/custom/pkab_marketlist`, version `20.0.1.4.0`, installed on RUKUN; 24 tests green):
numbers `<pkab_code>/ML/YYMM/NNN`; no department head or funding stage; stock products only; purchasing
reviews (`fpbd`), starts buying with a vendor (`buying`), and a receipt validated through `om_stock_barcode`
closes it (`done`), with partial receipts staying open.
- Report (2026-12-22): wizard "Marketlist Report" under PKAB, period and optional divisions; rejected excluded; one QWeb PDF with lines. Tests: 13 marketlist tests, 5 report tests.
- Issue to division (O16): "Issue to Division" creates an outgoing transfer to a per-division customer-type
  location. Issues can be partial; you cannot issue more than was received. COGS is booked on the product's
  expense account, and the analytic account of the division is on the move.

QA with the fresh `qa_pkab_marketlist` run (`/pkab,/pkab_marketlist`): 36 tests, 0 failed.

Not built: a store keeper group (core `stock.group_stock_user` is enough to validate receipts, tested) and Excel exports beyond Odoo's own list export.

### 3.11 Accounting mapping (2026-12-22, accounting view)

Principle: **money and stock are core Odoo accounting; PKAB only owns the internal request, its numbering and its
approval routing.** No custom code posts journal entries.

Two purchase kinds:

| Kind | Scope | Accounting |
| --- | --- | --- |
| Item request (`item_request`) | Items not in stock: supplies, equipment. Asset or expense depending on the product. | Expense, or asset (capitalised and depreciated) per product category/asset model. Charged to the division's analytic account. |
| Marketlist (`marketlist`) | Stock goods, COGS or not. Movement must be managed. | Storable products: receipt books Inventory against Stock Input (staging until the vendor bill); issue to a division books COGS against Inventory. |

Mapping:

| Step | Odoo piece | Effect |
| --- | --- | --- |
| Budget check at confirmation | `om_account_budget_purchase` (installed) | Confirmed PO amounts commit against the division's budget lines. |
| Cost tag | `dana` department analytic account (one per division, created by `dana`) | PO lines and cost lines carry the division. One analytic report covers all divisions (the division report). |
| Expense item | Product expense account, via PO and vendor bill | Expense charged to the division. |
| Asset item | Asset-type product with `om_account_asset` (installed) | Asset created and depreciated. How the bill creates the asset is still to verify. |
| Marketlist receipt | `stock_account` (installed) | Dr Inventory / Cr Stock Input (staging). |
| Vendor bill | core `account` | Dr Stock Input (or expense) / Cr Payable. |
| Marketlist issue to division | outgoing transfer to a per-division location, valued at cost | Dr COGS (analytic = division) / Cr Inventory. Built in `pkab_marketlist` 20.0.1.1.0 (tested). |

`dana` link: a PKAB purchase is bought on account, not with a cash advance. The link to `dana` is the budget and
the cost accounts (department analytic and budget lines), not a `dana` request.

What stays custom (`pkab`): the internal request before a vendor is chosen (a purchase order requires a vendor),
numbering per division, the approval routing (department head, purchasing review, funding), and the receipt
stage. Nothing else.

Open decisions for accounting:

| # | Question | Recommendation |
| --- | --- | --- |
| O15 | Asset or expense: decided by the product's category, or by the accounting manager per purchase? | **Decided:** product category by default; accounting manager override per request line. Built in `pkab` 20.0.1.2.0 (tested). |
| O16 | Marketlist items used by divisions: issue to division, or book cost at receipt? | **Decided:** issue to division with cost to the division's COGS. Built in `pkab_marketlist` 20.0.1.1.0 (tested): one outgoing transfer per issue to the division's location, analytic = division. |
| O17 | Should an item request be able to create a `dana` cash request? | No for now; purchases are on account. |

### 3.12 Business units (decision 2026-12-23)

A BU of the old application is a **company**, and Odoo already handles several companies. The BU list in
section 2 only describes the old application. The other BUs are out of scope: no divisions, no companies and
no records are created for them. Only BU `RSS` is migrated, into the existing company
`PT RUKUN Sahabat Senior`.

---

## 4. Data migration (`tools/import_pkab.py`)

Script for `odoo shell`; it reads the SQL dump directly, so no MySQL server is needed. Usage is in the header of
the file. It rolls back unless `PKAB_IMPORT_COMMIT=1`. It can be repeated: records already imported are
skipped (external ids `pkab_import.<table>_<id>`).

1. BU `RSS` only (3.12): 3,635 item requests and 2,921 marketlists.
2. Departments → existing Odoo departments, through `tools/pkab_department_map.csv`. Marketlists have no
   department in the dump, so their **site** is mapped. A commit outside a `qa_` database is refused until every
   row of the map says `confirmed = yes`.
3. Sites → no site model. The site name is kept in the purpose text of the marketlist.
4. Users → only people named on RSS records (34). Matched on e-mail or user name; the others are created
   **archived**, with the PKAB group of their old role and no password. Nobody gains access by the import.
5. Units → core `uom` where it exists, otherwise a unit of its own (Pack, Botol, Ikat, ...). The typed quantity and
   unit stay in `legacy_quantity`.
6. Marketlist items used by RSS → storable products under the product category `Marketlist`.
7. Item requests and marketlists → `pkab.request`: new number `<pkab_code>/[ML/]YYMM/NNN` by month of creation, old
   number in `legacy_code`, stage history kept with its users and dates. No purchase orders or stock moves.
8. Lines without a quantity cannot be lines in Odoo; they are kept as text in the purpose.
9. Requests waiting for the department head get a live `om_approval` request.
10. The run ends with a check of the dump against Odoo: records, stages, lines.

| Old status | Items | Marketlist |
| --- | --- | --- |
| `leader_acc` | `leader` | — |
| `purchasing_acc_1` / `purchasing_ml_1` | `fpbd` | `fpbd` |
| `purchasing_acc_2` | `funding` | — |
| `purchasing_acc_3` / `purchasing_ml_2` | `buying` | `buying` |
| `user_acc` (goods sent, receipt not confirmed) | `receiving` | `buying` |
| `selesai` | `done` | `done` |
| `cancel` | `rejected` | `rejected` |

---

## 5. Phases and checklist

Status as of 2026-12-25. Details in 3.10.

### Phase 0 — Infrastructure and spike (superseded)
- [x] The OCA `purchase_request` path is dropped: PKAB uses its own `pkab.request` model (decision 2026-12-21). The OCA gate (O12) no longer applies.
- [x] Company setting `po_double_validation = 'one_step'` on PT RUKUN Sahabat Senior (C1).
- [x] Spike: `om_approval` gating the department-head step (built in `pkab.request`).
- [x] PKAB scenario IDs and results in `docs/qa/test-scenarios.md`.
- [x] `dana` tests with both PKAB addons installed: 75 green on a fresh database (`DANA-REG`, 2026-12-23).

### Phase 1 — `pkab`
- [x] Manifest (`20.0.1.6.0`), groups, `ir.access.csv`, record rules.
- [x] `hr.department` (`pkab_code`, sequences); analytic per division via `dana`; RFQ picking type from the warehouse.
- [x] Stages, department-head approval and skip, `om_approval` flow, reject with reason, history.
- [x] Activities for the next actor; Odoo mails each one, following the user's notification preference. They close when the stage moves on. The requester is told about a rejection. Needs an outgoing mail server.
- [x] Core receipt reminder and date activity off on PKAB orders only (C11); new vendor dates become a note.
- [x] Server-side guards: stage and people of a request change through the workflow only; purchasing steps need the purchasing group; closed requests are locked (R10, D2).
- [x] Auto-complete cron: `receiving` for 3 days without confirmation → `done` (PKAB-T10).
- [x] Indonesian labels (`i18n/id.po`) in both addons. `RUKUN` shows them once Indonesian is activated there.
- [x] Accounting treatment per item (O15), tested.
- [x] Views, menus, tests (44 green on `qa_pkab`), QA on `RUKUN` done.

### Phase 2 — `pkab_marketlist`
- [x] Marketlist request type, stock products, numbering, `om_stock_barcode` receipt → `done` (hook on `stock.picking.button_validate`, C7).
- [x] Issue to division with COGS and division analytic (O16), tested.
- [x] Report wizard + QWeb PDF (ML-T05): period and division filters, rejected left out. Built 2026-12-22, `pkab_marketlist` 20.0.1.2.0.
- [x] Auto-close (O5): not wanted; open marketlists stay open (2026-12-23).
- [x] Tests (24 green) and QA run on `RUKUN`.

### Phase 3 — Data migration
- [x] Script `tools/import_pkab.py`, RSS only; dry run on a copy of RUKUN reconciles with the dump (2026-12-23).
- [x] `tools/pkab_department_map.csv` confirmed (O1, 2026-12-23).
- [x] The 2,030 marketlists that were sent but never confirmed stay open (O5, decided 2026-12-23).
- [ ] Run on `RUKUN` after a backup, with a fresh dump taken at cut-over.

### Phase 4 — Cut-over
- [x] Runbook: [PKAB_CUTOVER.md](PKAB_CUTOVER.md).
- [ ] Preparation (section 1 of the runbook): mail server, roles, vendors, accounts.
- [ ] Training; old application read-only; import with a fresh dump; links updated. One import, no delta: a second run
  does not update records.

---

## 6. Test plan (`TransactionCase` / `Form`, `post_install`, `-at_install`)

Scenario IDs below use the first design's state names. The built states are in 3.10 and in `docs/qa/test-scenarios.md`.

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
| PKAB-T13 | Free-text line in the RFQ wizard | RFQ line gets the `PKAB non-stock item` product, the free text as its name, UoM from the category |
| PKAB-T14 | Purchasing moves `fpbd` → `buying` skipping `funding` | Refused; requester gets the funding notice at `funding` |
| ML-T01 | Create marketlist | `<pkab_code>/ML/YYMM/001`; `approved`/`ml_purchasing` |
| ML-T02 | Purchasing adjusts qty, creates and confirms PO | `ml_sent` |
| ML-T03 | Store keeper validates a partial receipt, then the rest | `qty_done` per line; `done` when closed |
| ML-T04 | User of another division | Cannot see it |
| ML-T05 | Report wizard | PDF; cancelled excluded; filters respected |
| ML-T06 | Receipt validated with `om_stock_barcode` (all lines) | `done` with no requester step; partial receipt stays `ml_receiving` |
| DANA-REG | `dana` test suite after installing `purchase_request` | All green |
| IMP-T01 | Import fixture twice | Same counts; states/stages mapped |

QA per `AGENTS.md`: `-i pkab,pkab_marketlist --test-tags /pkab,/pkab_marketlist,/dana` on
`qa_pkab`; `-u` on `RUKUN`; drop `qa_pkab`; record results.

---

## 7. Open decisions

| # | Question | Recommendation |
| --- | --- | --- |
| O14 | Which of the 141 sites are still in use? | Closed 2026-12-21: sites are removed; the division is the cost tag. |
| O1 | Old RSS departments and marketlist sites → Odoo departments | **Decided 2026-12-23:** `tools/pkab_department_map.csv` (31 rows), confirmed. |
| O3 | Users in several departments | Main department only (R4). |
| O5 | 2,030 RSS marketlists sent but never confirmed (since 2023-12) | **Decided 2026-12-23:** keep them open, imported as `buying`. They have no purchase order, so purchasing closes them by hand with "Close without Receipt" (one or many, `pkab` 20.0.1.5.0), without a stock move. |
| O6 | Import all history? | Yes, without fake POs or stock moves. |
| O7 | Vendors, prices, vendor bills | Now native through `purchase`; set up vendors and buyers before go-live. |
| O8 | Link `funding` stage to a `dana` cash request? | Later bridge. |

Settled 2026-12-21: one general warehouse, no site model: the division is the cost tag (former O13, removed 2026-12-21); new codes only (9); PKAB items free text, marketlist items from stock, UoM from core `uom` (5, 6); `funding` mandatory (8); barcode receipt drives marketlist `done` (10); Pendamping out of scope (3); conflicts C1–C11 in 3.9. Settled: `dana` rules (codes on divisions, per-division numbering, same-person skip, no
division-head stage); WhatsApp removed (activities + email only); OCA `purchase_request` +
core `purchase`/`stock` as the dataset (former O10); wait for the OCA merge of
`purchase_request` into `20.0` before any install (former O12).
