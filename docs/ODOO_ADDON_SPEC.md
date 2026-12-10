# FPD (Aplikasi Pengajuan Dana) — Functional & Technical Specification for an Odoo Custom Addon

> **Audience:** an AI coding agent that will implement this system as an Odoo addon.
> **Source of truth:** the Laravel 13 codebase in this repository (`app/`, `routes/`, `resources/adminapp/`, `config/`).
> **Goal:** reproduce the *behaviour* below in Odoo. Do not copy the Laravel code structure; re-design it in Odoo idioms. Where the legacy code is inconsistent or buggy, follow Section 15 ("Defects — do not copy").
> **Language note:** domain terms are Indonesian. Glossary in Section 1. Code identifiers (status values, codes) must be preserved exactly because external systems (Accurate) and existing data depend on them.

---

## 0. Target platform (confirmed by user)

- **Odoo 20** (Community), with the **OCA accounting addons** already available in the server's addons path. Reuse them instead of rebuilding accounting primitives.
- **Verification status:** a web search found OCA branches only up to **18.0/19.0** (e.g. `account_budget_oca` 18.0, `account_fiscal_year` 19.0 on PyPI) and **no 20.0 branch**. Before coding, the implementer MUST check each module's `20.0` branch in the OCA GitHub repos (`OCA/account-budgeting`, `OCA/account-financial-tools`, `OCA/account-invoicing`, `OCA/account-payment`, `OCA/account-reporting`) and install-test it. If a module has no 20.0 branch, port it or ask the user; do not assume.
- Core Odoo accounting (`account` module: `account.account`, `account.move`, `account.analytic`) is always present and is the first choice for any accounting concept.

## 0.1 Reuse map (what to use instead of building)

| Concept in this spec | Use in Odoo 20 | Build custom? |
| --- | --- | --- |
| Chart of accounts (`dana.account`, `projection_lock`) | Core `account.account`, extended with `x_projection_lock` and dept m2m via `_inherit` | Extension only |
| Department | `hr`/`account.analytic.account` or a small `dana.dept` (decide, Q9) | Small |
| Budget / projections (`cash_out_projections`, `cash_in_projections`) | OCA `account_budget_oca` (`crossovered.budget`, `crossovered.budget.lines`) keyed by account and month; dept via analytic account | Glue code for the max-amount engine (Section 7) |
| Fiscal periods | OCA `account_fiscal_year` if the company uses fiscal years | No |
| Journal / voucher posting | Core `account.move` (journal entry); attachment via `ir.attachment` | Only the Accurate client |
| Payment vouchers (BKK) and payment orders | Core `account.payment` / OCA `account_payment_order` (if used) | Only numbering |
| Adjustments (budget moves) | Model on top of `account_budget_oca` or a small custom model | Custom (no OCA equivalent) |
| Reports / cash-flow | OCA `account_financial_report` family if installed; otherwise pivot views | Dashboard only |
| FPD request + approval workflow | None in OCA | **Custom** (`dana_fpd`) |
| Accurate integration | None | **Custom** |
| WhatsApp / email notifications | `mail` core + `mail.template`; WhatsApp custom | Custom WhatsApp client |

Rule for the implementer: if an OCA module covers a concept, depend on it and extend; do not duplicate its models.

## 0. How to use this document

1. Read sections 1–4 to learn the vocabulary, actors and data.
2. Sections 5–8 are the **business rules** — these are mandatory behaviour.
3. Section 9–10 describe **integrations** and **notifications**.
4. Section 11 is the **API/route inventory** (map each to an Odoo controller or model method).
5. Section 12 is the **Odoo blueprint** (module layout, models, security, views, cron).
6. Section 13 lists **open decisions** the implementer must surface to the user rather than silently choose.
7. Section 14 gives **acceptance scenarios** that the Odoo implementation must pass.
8. Section 15 lists **defects** that must not be carried over.

Requirement keywords: **MUST** = mandatory behaviour; **SHOULD** = recommended; **MAY** = optional.

---

## 1. Glossary

| Term (code) | Meaning | Notes |
| --- | --- | --- |
| **FPD** | *Form Pengajuan Dana* — a cash/fund request (disbursement request). | Main document. Table `fpds`, model `Fpd`. |
| **Pengajuan Dana** | UI label for FPD create/list screens. | |
| **LRD** | Realisation stage of an FPD (*realisasi dana*: actual amounts spent + transfer proof). | Same table `fpds`, separate controller `LrdApiController`. The abbreviation is not expanded in code; treat as "realisation report". |
| **BU** | *Business Unit* — a company/unit the data belongs to. Has a short `code` (e.g. used as prefix). | Table `bus`. Almost everything is scoped by BU. |
| **Dept** | Department inside a BU. | Table `depts`. FPD belongs to one dept. |
| **Site** | Physical location/cost site, attached to each FPD line. | Table `sites`. Default site name `-`. |
| **Account / COA** | Chart-of-accounts line (code + name), belongs to a BU, has a `parent_id` tree. Budget is set per account. | Table `accounts`. Model `Account`. `projection_lock` = budget limit enforced. |
| **Projection (cash-out)** | Planned monthly spend per account and dept. | Table `cash_out_projections`. |
| **Projection (cash-in)** | Planned monthly receipts by cash-in type. | Table `cash_in_projections`. |
| **Cash In** | Incoming money contract/invoice (Revenue, Loan Prisma, Loan Bank). | Table `cash_ins` + `cash_in_items` (instalments/receipts). |
| **Adjustment** | Manual move of budget between periods (`type=1` Period) or between accounts (`type=2` COA). Needs approval (status 1 → 9). | Table `adjustments`, status history `status_adjustment`. |
| **Additional Limit** | Extra budget granted to an account for a month/dept. Approved status 9. | Table `additional_limits`, history `status_additional`. |
| **Dompet** | Opening cash/wallet balance per BU at a date (used for "saldo awal" in dashboard). | Table `dompet`. |
| **Partner** | Counterparty of cash-in (type Revenue / Loan Prisma / Loan Bank). | Table `partners`. |
| **Journal / JV** | Accounting journal voucher pushed to Accurate. | Table `journals` (import staging). |
| **Accurate** | External accounting SaaS (accurate.id). Target for journal vouchers and GL account lookup. | See Section 9. |
| **Whacenter** | WhatsApp gateway (HTTP API) used for notifications. | See Section 10. |
| **Klasifikasi** | Cost classification on an FPD: `Operasional`, `Hutang_Supplier`, `Hutang_NonSupplier`, `COGS-MC`, `COGS-LC`. | Drives dashboard totals. |
| **MC / LC** | Material Cost / Labor Cost (COGS). | Linked to auto-created accounts `{BU}-COGS-MC` / `{BU}-COGS-LC`. |
| **Leader / Direktur / Finance** | Approval roles (BU-scoped role titles). | Section 6. |
| **code** | Request number, format in 5.1. | |
| **code_voucher** | Payment voucher number `BKK/{BU}/{MMYYYY}/{id}`. | |
| **code_voucher_lrd** | Journal/realisation voucher number `JV/{BU}/{MMYYYY}/{id}`. | |
| **Lampiran** | Supporting attachments of the request. | Media collection `fpd_lampiran`. |
| **Bukti transfer** | Proof of transfer after payment (realisation). | Media collection `fpd_bukti_transfer`. |
| **Saldo awal** | Opening balance for a dashboard period. | |
| **RAT** | Abbreviation used only in validation messages ("Lakukan penambahan RAT dengan adjustment / additional"). Its meaning is not defined in code; most likely the approved budget plan. | Confirm with the user before using it in Odoo labels. |

---

## 2. System overview

### 2.1 What the system does
An internal web application where departments raise **cash requests (FPD)** against an account budget. The request is approved through a chain of BU roles, paid by Finance, then **realised** (actual amounts entered per account line, transfer proof uploaded), and finally **journaled** to Accurate. The system also tracks **cash-in** (receivables / loans), **cash-out projections**, **budget adjustments**, **additional limits**, and shows a **dashboard** and **weekly cash flow**.

### 2.2 Technical stack (current implementation)
- Backend: Laravel 13, PHP 8.5, MariaDB 10.11.
- Auth: Laravel session login (`laravel/ui`, login by **`username`**) for the web app; Laravel Sanctum (`auth:sanctum`) for `/api/v1/*`.
- Frontend: Vue 2.7 SPA (admin area `resources/adminapp`) built with Vite, served by Blade `layouts/admin/app` at `/admin/*`. Element/Bootstrap-Material UI, vue-easytable datatables, CASL for ability checks.
- Files: `spatie/laravel-medialibrary` (disk from `MEDIA_DISK`, default `public`), attachments are streamed via `/storage/private/{path}` behind auth.
- Excel: `maatwebsite/excel` (journal import and cash-out projection export).
- Queue: `QUEUE_CONNECTION=sync` by default (notifications implement `ShouldQueue` but run synchronously unless a real queue is configured).
- Mail: SMTP configurable (`MAIL_MAILER`; default `log`).
- Deployment: Docker (nginx + php-fpm + MariaDB + Adminer), see `docs/DOCKER.md`, `docs/PRODUCTION.md`.

### 2.3 Actors
| Actor | How they are identified | Typical actions |
| --- | --- | --- |
| **Requester (staff)** | BU role with no approval title; has dept membership | Creates FPD, uploads lampiran. Edit rights come from the `fpd_edit` permission; the code does not check ownership on update. |
| **Leader** | BU role title `leader` | Creates FPD (auto-skips one step), approves requests and realisations. |
| **Direktur** | BU role title `direktur` | Approves (shortcut step). |
| **Finance** | BU role title `finance` | Approves, schedules and processes payment, uploads transfer proof. |
| **Admin** | Role title `Admin` (global) or permission `admin` | Manages master data, users, roles, permissions, Accurate tokens, journal import. |
| **Accurate (external system)** | OAuth token + per-BU session | Receives journal vouchers. |

---

## 3. Data model

> The database schema is **not** in the working tree (migrations were removed). The authoritative field list is the model layer (below). Older migrations (2023) can be recovered from git: `git show 68a53d4^:database/migrations/<file>`. Use them only as a hint for column types; the models are newer.

Conventions: every table has `id`, `created_at`, `updated_at`. Money fields are decimals. Dates in DB are `Y-m-d` (or `Y-m-d H:i:s`); the UI shows `d-m-Y` (`config/project.php`: `date_format = d-m-Y`, `datetime_format = d-m-Y H:i:s`). Odoo should store `Date`/`Datetime` natively and only format in views.

### 3.1 Master data

**Bu** (`bus`) — fields: `code`, `name`, `accurate_bu_id`, `accurate_session`, `accurate_host`, `accurate_session_expired` (date). Computed `status`: `Connected` if `accurate_session_expired` is in the future, else `Not Connected`.
Relations: has many `accounts`, `depts`, `fpds`; many-to-many `users` through `bu_role_user` (carries `role_id`). `sites`, `partners`, `dompet` and `cash_ins` reference the BU via `bu_id` (no reverse relation declared in the model).

**Dept** (`depts`) — `code`, `name`, `bu_id`. Many-to-many with `users` (table `dept_user`) and with `accounts` (table `account_dept`).

**Site** (`sites`) — `name`, `bu_id`. A site named `-` is always offered as a choice.

**Partner** (`partners`) — `name`, `type` (`1` Revenue, `2` Loan Prisma, `3` Loan Bank), `bu_id`.

**Account** (`accounts`) — `code`, `name`, `bu_id`, `parent_id` (self-tree), `projection_lock` (boolean). Label: `projection_lock=1` → "Dibatasi" (limited), else "Tidak Dibatasi" (unlimited). Many-to-many with `depts`.
- Leaf accounts are the ones selectable on FPD lines (`parent_id IS NOT NULL` in the create form).

**Dompet** (`dompet`) — `bu_id`, `amount`, `date`. Opening balance snapshots used for dashboard "saldo awal".

### 3.2 Users, roles, permissions
- **User** (`users`) — `name`, `username` (login), `email`, `no_hp` (WhatsApp number), `password`, `notifable_email` (bool), `notifable_wa` (bool), `has_completed_survey`.
- **Role** (`roles`) — `title`. Global catalogue, but *assignment is per BU*.
- **Permission** (`permissions`) — `title`. Linked to roles via `permission_role`.
- **BuRoleUser** (`bu_role_user`) — `user_id`, `bu_id`, `role_id`. The *only* place that grants a role in a BU. A user may hold different roles in different BUs.
- **Dept membership** (`dept_user`) — a user can only act on FPDs whose `dept_id` is in their depts.

### 3.3 FPD (`fpds`) — the core document
| Field | Type | Meaning |
| --- | --- | --- |
| `id` | int | |
| `code` | string | Request number (5.1). |
| `code_voucher` | string | Payment voucher `BKK/...` (5.2). Can be typed by user, else generated. |
| `code_voucher_lrd` | string | Journal/realisation voucher `JV/...` (5.2). |
| `name` | string | Purpose / title of the request ("Untuk"). |
| `ket` | text | Remark. Used as rejection reason and as journal description prefix. |
| `transact_type` | enum | `CASH` or `TRANSFER`. |
| `klasifikasi` | enum | `Operasional`, `Hutang_Supplier`, `Hutang_NonSupplier`, `COGS-MC`, `COGS-LC`. |
| `bu_id`, `dept_id`, `user_id` | FK | Owner BU, dept, creator. |
| `status` | string code | See Section 4.1. Stored as string. |
| `req_date` | date | Requested date. Required. |
| `processed_date` | date | Date Finance processed/paid. Required when status is 3. Defaults to `req_date` on create. |
| `realization_date` | date | Date of realisation. |
| `journaled` | int | `0/null` = not journaled, `1` = pushed to Accurate. |

Computed (not stored):
- `total_amount` = Σ `fpd_items.amount`; `total_real_amount` = Σ `fpd_items.real_amount`.
- `accurate_total` = Σ `real_amount` (used as credit amount in journal).
- Labels for status, journaled, transact type, klasifikasi.
- `lampiran`, `bukti_transfer` = media lists with URL `APP_URL/storage/private/...`.

Relations: `items` (FpdItem), `statusHistories` (StatusHistory), media collections `fpd_lampiran`, `fpd_bukti_transfer`.

### 3.4 FPD line (`fpd_items`)
`fpd_id`, `account_id`, `site_id`, `amount` (requested), `real_amount` (realised), `ket` (memo).
- On create: `real_amount = amount` (process/FPD store). Realisation overwrites `real_amount`.
- Items are **deleted and re-inserted** on each update (legacy behaviour). Odoo SHOULD update lines in place (see 12.4).

### 3.5 Status history (`status_histories`)
`fpd_id`, `status` (string code), `user_id` (actor), timestamps. Every state change writes one or two rows. Creating a row triggers notifications (Section 10).

### 3.6 Budget/cash-out projections (`cash_out_projections`)
`bu_id`, `coa_id` (account), `dept_id`, `date` (any day in the month; only year+month used), `projection_amount`, `name` (optional), `cash_in_id` (set when auto-created from a cash-in contract).

### 3.7 Cash-in projections (`cash_in_projections`)
`bu_id`, `cash_in_type` (1/2/3), `date`, `projection_amount`.

### 3.8 Cash-in (`cash_ins`) and items (`cash_in_items`)
- `cash_ins`: `bu_id`, `partner_id`, `number`, `date`, `transaction_type` (`1` Kontrak, `2` Invoice), `cash_in_type` (`1` Revenue, `2` Loan Prisma, `3` Loan Bank), `amount`, `mc_percentage`, `lc_percentage`, `ket`, `status` (boolean: `false`=Open, `true`=Closed).
- `cash_in_items`: `cash_in_id`, `date`, `real_amount`, `ket`, `status_paid` (boolean). These are the actual receipts.

### 3.9 Adjustments (`adjustments`) and history (`status_adjustment`)
`type` (`1` Period, `2` COA), `source_coa_id`, `destination_coa_id` (nullable), `source_date`, `destination_date` (nullable), `amount`, `dept_id`, `status`, `ket`, `reject`, `user_id`, `processed_date`.

### 3.10 Additional limits (`additional_limits`) and history (`status_additional`)
`coa_id`, `dept_id`, `date`, `amount`, `status`, `ket`, `reject`.

### 3.11 Integration (`integrations`)
Single row with `id = 1` holding Accurate credentials: `client_id`, `client_secret`, `access_token`, `refresh_token`, `expire_date`, `status` (`available` / `expire`), `oauth_callback`, `scope`, `name`. Never expose `client_secret` or tokens to the browser.

### 3.12 Journal staging (`journals`)
Columns from the Excel import: `no_journal`, `trans_date`, `keterangan`, `no_detail`, `account_no`, `ket`, `account_type`, `amount`, `memo`.

---

## 4. Enumerations (must be preserved exactly)

### 4.1 FPD status (`fpds.status`, stored as string)
| Code | Label (Indonesian, keep) | Stage |
| --- | --- | --- |
| `0` | Menunggu Persetujuan Leader | Request (Pengajuan) |
| `1` | Menunggu Persetujuan Direktur | Request |
| `2` | Mengetahui Finance Manager | Request |
| `3` | Menunggu Penjadwalan Finance | Request (finance scheduling; `processed_date` required) |
| `4` | Menunggu Proses Finance | Request (finance processing) |
| `5` | Confirm, Menunggu Realisasi | Realisation starts (LRD) |
| `6` | Realisasi, Menunggu Persetujuan Leader | Realisation |
| `7` | Realisasi, Menunggu Proses Finance | Realisation |
| `8` | Konfirmasi Selisih oleh User | Realisation (difference confirmation) |
| `9` | Selesai | Done (journal-eligible) |
| `99` | Tidak Disetujui | Rejected (terminal) |

Stage groupings used by the UI and reports:
- **Process list (Pengajuan Dana):** `status < 5`.
- **Realisation list (LRD):** `status IN (5,6,7,8)`.
- **Done list (FPD Done / Journal):** `status >= 9` (see defect D-6: this also matches `99`).
- **Cost totals on dashboard:** "realized" = status 4..10 with `processed_date` in range; "unrealized" = status < 5 by `req_date`.
- **Budget consumption (cash-out actual):** `0 <= status < 10` (excludes `99`).

### 4.2 Other enums
- `Fpd.transact_type`: `CASH`, `TRANSFER`.
- `Fpd.klasifikasi`: `Operasional`, `Hutang_Supplier`, `Hutang_NonSupplier`, `COGS-MC`, `COGS-LC`.
- `Fpd.journaled`: `null`/`0` = "Belum Dijurnal", `1` = "Sudah Dijurnal".
- `Adjustment.type`: `1` Period, `2` COA.
- `Adjustment.status` and `AdditionalLimit.status`: `1` Menunggu Persetujuan Direktur, `9` Selesai, `99` Tidak Disetujui.
- `CashIn.transaction_type`: `1` Kontrak, `2` Invoice.
- `CashIn.cash_in_type` / `Partner.type`: `1` Revenue, `2` Loan Prisma, `3` Loan Bank.
- `CashIn.status`: boolean, `false` Open / `true` Closed.
- `CashInItem.status_paid`: boolean.
- `Account.projection_lock`: boolean.

---

## 5. Business rules

### 5.1 Request number — `code`
Built on create as:

```
code = BU.code + Dept.code + YY + MM + NNN
  YY  = last two digits of current year
  MM  = two-digit current month
  NNN = zero-padded 3-digit sequence
```
Sequence `NNN`: if an FPD already exists for the same BU in the same year+month, take the **last** one (by id) and use `intval(last 3 chars of its code) + 1`; otherwise use `count(FPDs of same BU, year, month) + 1`. Pad to 3 digits.
> SHOULD: implement with an Odoo `ir.sequence` per BU per month, or a locked counter, to avoid duplicates under concurrency (legacy code has a race condition, defect D-9).

### 5.2 Voucher numbers
- `code_voucher` (payment voucher, *BKK* = bukti kas keluar): `BKK/{BU.code}/{MMYYYY}/{fpd.id}`. Generated on create **only if the user left `code_voucher` empty**. User-entered value is kept as is.
- `code_voucher_lrd` (journal/realisation voucher): `JV/{BU.code}/{MMYYYY}/{fpd.id}`. Set when realisation is approved (`approve=1` in LRD) and when realisation is confirmed with `approve=2`. Re-generated on every `approve=1` in the LRD flow.
- Journal number pushed to Accurate = `code_voucher_lrd ?? code_voucher`.

### 5.3 Creating an FPD (requester side)
Input: `bu_id`, `dept_id`, `name`, `req_date` (required), `processed_date` (optional), `transact_type` (required, enum), `klasifikasi` (required, enum), `code_voucher` (optional), `ket`, `items[]` (required, ≥1).
Each item: `account` (account id, required), `amount` (required), `site_id`, `ket`.

Initial status:
- If the creator has role `leader` in that BU → status `1` (Menunggu Direktur) and **two** history rows are written: `0` (created by leader) and `1`.
- Otherwise → status `0`, one history row `0`.
- Creator = `user_id`. Dept must be one the user belongs to (enforced in list queries).
- `processed_date` defaults to `req_date` if empty.

**Budget check at create:** for each item, if `account.projection_lock = true` then `amount <= max_amount(account, processed_date, dept)` (see 7). The message: "Nominal pengajuan harus kurang dari maksimum yang dibatasi". Accounts with lock = false are not checked. In the legacy code this check is a request rule (`validation.*.amount` in `StoreFpdRequest`) that reads `source_amount` and `projection_lock` from a `validation` array sent by the client, so it is only as trustworthy as the client (defect D-21). Odoo MUST compute `max_amount` on the server.

### 5.4 Request approval flow (FPD Process controller, `/api/v1/fpd-processes/{id}`)
Input on update: `approve` (`"1"` approve, `"0"` reject, `"2"` skip realisation), `button` (`"reject"` changes item handling), optional `lampiran[]`, `bukti_transfer[]`.

Transition table for `approve = "1"` (applies when `status < 9`):

| Current status | Actor role (in this BU) | Next status | History rows written |
| --- | --- | --- | --- |
| `0` | `direktur` | `2` (shortcut) | `1` then `2` |
| `1` | `finance` | `3` (shortcut) | `2` then `3` |
| `5` | `leader` | `7` (shortcut) | `6` then `7` |
| any other | any | `status + 1` | one row with new status |

Transition for `approve = "0"` (any status `< 9`): → `99` (rejected, terminal). Notification sent to creator (Section 10).

Transition for `approve = "2"` (no realisation needed): → `9` directly, `real_amount = amount` for all lines, history rows written, `code_voucher_lrd` = `code_voucher` (process controller) — see defect D-3 for an inconsistency.

Rules that apply on every update:
- Lines are replaced: all old `fpd_items` are deleted and re-created from payload. **Exception:** if `button = "reject"`, lines are left unchanged.
- For a line on update: `real_amount = amount` if the status at save time is `<= 5`, otherwise the payload's `real_amount`.
- When status `>= 5`, lampiran files are renamed to `{code_voucher}-{n}.{ext}` and bukti transfer files to `{code_voucher_lrd}-{n}.{ext}` (`n` = 1-based index).
- Validation on update: `processed_date` required when status is `3`; `items.*.real_amount` required when status is `5`.

### 5.5 Realisation flow (LRD controller, `/api/v1/lrds/{id}`)
Available for FPDs with status 5–8.
- Input: same shape as 5.4, but each line must provide `real_amount`.
- Each `approve = "1"` also regenerates `code_voucher_lrd` (5.2).
- Transitions for `approve = "1"` (`status < 9`):

| Current status | Actor role | Next status | Notes |
| --- | --- | --- | --- |
| `0` | `leader` | `2` | Legacy shortcut; see D-4. |
| `5` | `direktur` | `7` | Skips `6`. |
| `1` | `leader` | `3` | Odd shortcut; see D-4. |
| any other | any | `status + 1` | |

- `approve = "0"` → `99`.
- `approve = "2"` → `9`, `code_voucher_lrd` regenerated, every line's `real_amount` set to its `amount`.
- Realisation difference per request = `total_amount − total_real_amount` (shown as `difference_amount`, formatted `id-ID`).

> **Odoo decision needed:** the exact approver matrix per status. The code only enforces the shortcut rows above; the generic `status + 1` transitions are open to any user holding the BU's `fpd_edit` gate. See Section 13, Q1.

### 5.6 Legacy FPD endpoint
`/api/v1/fpds` (`FpdApiController`) implements the same ladder but uses **global** role checks (`hasRole`) and has no realisation step. The current UI uses `fpd-processes` and `lrds`. Treat `/fpds` as legacy and do not port it unless a client still calls it.

### 5.7 Reading and visibility rules
- Process list: FPD where `bu_id = X`, `dept_id IN user.depts`, `status < 5`.
- Realisation list: same scope, `status IN (5,6,7,8)`.
- Done list: same scope, `status >= 9`.
- Detail/edit: requires the BU gate (Section 6). Processes check `{BU.code}-fpd_show` / `-fpd_edit`.
- Attachments are served only to authenticated users (`auth.storage` middleware).

### 5.8 Accounts available on FPD lines
Account list for the create/edit form: `parent_id IS NOT NULL` (leaf accounts) within the BU. Each line also carries `source_amount` (the max amount for that account, Section 7) and `projection_lock`.

### 5.9 Cash-in and automatic cost projections
Creating a **cash-in** with `transaction_type = 1` (Kontrak) does:
1. `firstOrCreate` account `{BU.code}-COGS-MC` (name `COGS-Material-Cost`, `projection_lock = true`) and `{BU.code}-COGS-LC` (name `COGS-Labor-Cost`, `projection_lock = true`) for the BU; if they have no depts, sync them with all depts of the BU.
2. Create two `cash_out_projections`:
   - MC: `projection_amount = mc_percentage × amount / 100`, `date = cash_in.date`, `coa = COGS-MC`.
   - LC: `projection_amount = lc_percentage × amount / 100`, `date = cash_in.date`, `coa = COGS-LC`.
   - `dept_id` = the BU's first dept (see D-8).
On **update** of such a cash-in, the two projections are recalculated (`date`, `projection_amount`). On **delete**, both projections are removed.
Cash-in items (`cash_in_items`) are synchronised on update: items missing from the payload are deleted, items with an id are updated, items without an id are created.

### 5.10 Adjustments (budget moves)
- Create/update (`StoreAdjustmentRequest`): `type`, `source_coa_id`, `source_date`, `destination_date` (optional), `destination_coa_id` (optional), `amount` (must be ≤ source amount), `ket`, `dept_id`, `status`.
- Each save writes a `status_adjustment` row.
- **Mass approve** (`POST adjustments/massUpdate`): sets all given ids to `status = 9` and writes history.
- Effects on balances: see 7.1 (only `status = 9` counts).

### 5.11 Additional limits
- Same pattern as adjustments: create/update writes history; `massUpdate` sets `status = 9`.
- Only `status = 9` counts toward the max amount (7.3).

### 5.12 Projections (plan)
- **Cash-out projection** (`cash-out-projections`): create one or many rows per BU (`items[]` of `coa_id`, `date`, `projection_amount`, `dept_id`). Export to Excel (`export-xlsx`) with optional `deptId` filter.
- **Cash-in projection** (`cash-in-projections`): one row per `cash_in_type` and date.

---

## 6. Authorization model

### 6.1 Roles and permissions
- A **role** (`roles.title`) is granted to a user **within a BU** via `bu_role_user`.
- Known role titles: `leader`, `direktur`, `finance`, `Admin` (global).
- **Permissions** (`permissions.title`) are attached to roles. Known titles used in code:
  - FPD: `fpd_access`, `fpd_create`, `fpd_show`, `fpd_edit`, `fpd_delete`.
  - Budget: `cash_in_access`, `cash_in_create`, `cash_in_edit`, `cash_in_delete`, `projection_access`, `projection_create`, `adjustment_access`, `adjustment_create`, `adjustment_edit`, `adjustment_delete`, `account_access`, `account_create`, `account_show`, `account_edit`, `account_delete`.
  - Approval/status markers: `leader`, `direktur`, `admin`, and the numeric titles `0`–`8`.

### 6.2 How the legacy gate works (must be understood, then replaced)
`AuthGates` middleware runs on each request:
1. Loads all `bu_role_user` rows of the user, with role permissions.
2. For each permission title:
   - If the title is in the BU-scoped list (`fpd_*`, `leader`, `direktur`, `0`–`8`, `admin`, `cash_in_*`, `projection_*`, `adjustment_*`), the gate name becomes **`{BU.code}-{title}`**.
   - Otherwise the gate name is the plain title (global).
3. Defines a gate for each resulting name that always returns `true`.
Therefore a check like `Gate::denies('ABC-fpd_edit')` means: *the user has permission `fpd_edit` in the BU with code `ABC`*. An undefined gate is denied.

### 6.3 Target model for Odoo
- Create Odoo groups: `dana_user` (base), `dana_leader`, `dana_direktur`, `dana_finance`, `dana_admin`.
- Create model `dana.bu.role` (BU ↔ user ↔ role) to mirror `bu_role_user`; the group membership is derived from it (a user is in `dana_leader` if they hold the leader role in *any* BU; per-BU checks are done in code with the `dana.bu.role` table).
- Record rules (`ir.rule`): a user sees FPDs only where `bu_id` ∈ their BUs AND `dept_id` ∈ their depts.
- Per-action checks: `fpd_create`, `fpd_edit`, `fpd_show`, `fpd_delete`, `cash_in_*`, `projection_*`, `adjustment_*`, `account_*` — implemented as role permissions on the BU (no need to replicate the `{code}-title` string gate).
- Dept membership: `dana.dept` ↔ `res.users` many2many.

---

## 7. Budget engine (the most important calculation)

All amounts are per **account × dept × calendar month (M)**. Month and year are taken from the relevant date column.

### 7.1 Components
```
projection(M)        = Σ cash_out_projections.projection_amount
                         where coa = account, dept = D, month(date) = M
actual_out(M)        = Σ fpd_items.real_amount
                         where item.account = account
                           and fpd.dept = D
                           and 0 <= fpd.status < 10          (99 excluded)
                           and month(COALESCE(fpd.processed_date, fpd.req_date)) = M
adj_out(M)           = Σ adjustments.amount
                         where source_coa = account, dept = D, status = 9
                           and month(source_date) = M        (any type)
adj_in_period(M)     = Σ adjustments.amount
                         where source_coa = account, type = 1, dept = D, status = 9
                           and month(destination_date) = M
adj_in_coa(M)        = Σ adjustments.amount
                         where destination_coa = account, type = 2, dept = D, status = 9
                           and month(source_date) = M

balance(M)           = projection − actual_out − adj_out + adj_in_period + adj_in_coa
additional(M)        = Σ additional_limits.amount
                         where coa = account, dept = D, status = 9, month(date) = M
max_amount(M)        = balance(M) + additional(M)
```

### 7.2 Usage
- **Create/edit FPD:** the UI and server compare each line amount to `max_amount(account, processed_date, dept)` when `projection_lock = true`. On edit, the line's own already-saved `real_amount` is added back to the limit (so editing does not double-count the same request). Note: `edit` adds the line's existing real amounts for the same account on the same FPD (legacy `FpdProcessApiController::edit`).
- **Realisation:** `getMaxAmountLrd` computes `max_amount` plus, for each account on the FPD, the **smaller** of (amount already saved on this FPD for that account) and (amount currently entered for it) — see `AccountApiController::getMaxAmountLrd`. The LRD request rule (`UpdateLrdRequest`, `validation.*.amount`) rejects an amount above `source_amount` for locked accounts, using the same client-supplied `validation` array as D-21.
- **Dashboard:** uses the same components aggregated over a date range (see 8).

### 7.3 Invariants for the Odoo implementation
- Only `status = 9` adjustments and additional limits count.
- `99` (rejected) FPD lines never count toward actual spending.
- Use `processed_date` when present, otherwise `req_date`, to assign spending to a month.
- All sums must be computed in the account currency (single currency assumed; see 13, Q4).

---

## 8. Dashboard and cash flow

### 8.1 Dashboard (`GET /api/v1/dashboard`)
Inputs: `bu_id`, optional `startDate`/`endDate` (monthly series), `startDateSummary`/`endDateSummary` (summary period), optional `dept` (single dept id) for the per-COA chart.

**Summary block** (for the period [S, E]):
- `saldo_awal` = latest `dompet.amount` before S + Σ cash-in items' `real_amount` before S (linked to BU cash-ins) − Σ FPD line `real_amount` before S where FPD `processed_date` before S and `status` between 4 and 10.
- Cash in:
  - `rev`, `loan_prisma`, `loan_bank` — *unrealized* = for cash-ins of that type with `status = Open (0)` and date in [S,E]: Σ `amount` − Σ paid item amounts. *Realized* = Σ `cash_in_items.real_amount` with `status_paid = 1` and item date in [S,E] for that type.
  - `cash_in` = sum of the three.
- Cash out:
  - Classes `mc` (COGS-MC), `lc` (COGS-LC), `opex` (Operasional), `hutang_supplier`, `hutang_nonsupplier`.
  - *Unrealized* = Σ `fpd_items.amount` for FPDs of the class with `status < 5` and `req_date` in [S,E].
  - *Realized* = Σ `fpd_items.real_amount` for FPDs of the class with `status 4..10` and `processed_date` in [S,E].
  - `cash_out` = sum of the classes.
- `diff` = `saldo_awal + cash_in − cash_out` (both unrealized and realized variants).

**Monthly series** (one bar per month in the range; `projection` vs `actual`, plus `actual / projection` ratio):
- Cash in: `projection` = Σ `cash_in_projections.projection_amount` for the month; `actual` = Σ `cash_in_items.real_amount` for items dated in that month (all items, no `status_paid` filter).
- Cash out: `projection` = Σ `cash_out_projections.projection_amount` for the month; `actual` = Σ `fpd_items.real_amount` where the FPD's `processed_date` is in that month (no status filter, so this includes rejected FPDs — see D-22).

**Per-dept COA chart** (`dataCoaDept`): for each account linked to the dept (`dept.coa`): `projection` = Σ that account's `cash_out_projections` dated in the range (**no dept filter**); `actual` = `getTotalCashOutActual` (dept-filtered, status 0..9, `COALESCE(processed_date, req_date)` in range).

### 8.2 Weekly cash flow (`GET /api/v1/weekly-cashflow`)
Input: `bu_id`, `startDate`, `endDate` (`d-m-Y`). Returns `cash_in` (cash-ins that have items dated in range, with those items) and `cash_out` (FPDs with `status < 9` and `processed_date` in range, with their items). Both are bucketed into **consecutive 7-day buckets starting at `startDate`** (not ISO weeks), each labelled `d/M/y`, with the last bucket clipped to `endDate`. See `CashflowApiController::groupByWeekCashIn/Out`.

### 8.3 Calendar
`GET /api/v1/calendar` returns FPDs with `status < 9` for the user's BUs (and depts) for a calendar view. The exact event-date field is decided in the Vue calendar component (`resources/adminapp/js/cruds/Fpds/Calendar.vue` and `store/cruds/Calendar`); verify before porting.

---

## 9. Accurate (accounting) integration

### 9.1 Configuration
- App-level credentials in `integrations` row `id = 1`: `client_id`, `client_secret`, `oauth_callback`, `scope` (`item_view item_save customer_save sales_invoice_save glaccount_view`). The file `config/accurate.php` holds empty defaults and the local callback `http://127.0.0.1:8000/accurate/callback`.
- Per BU: `accurate_bu_id`, `accurate_session`, `accurate_host`, `accurate_session_expired`.

### 9.2 OAuth flow (run by an Admin)
1. `GET /accurate/get-token` → shows a link to `https://account.accurate.id/oauth/authorize?client_id=…&response_type=code&redirect_uri=…&scope=…`.
2. User authorises; Accurate redirects to `GET /accurate/callback?code=…`.
3. Server exchanges code: `POST https://account.accurate.id/oauth/token` with HTTP Basic `client_id:client_secret`, form body `code`, `grant_type=authorization_code`, `redirect_uri`.
4. Store `access_token`, `refresh_token`, `expire_date = now + 20 days`, `status = available`.
5. `GET /api/v1/accurate-token` marks status `expire` when `expire_date` has passed.
> The refresh token is stored but **never used** — no automatic refresh exists (see D-7). Odoo SHOULD implement refresh.

### 9.3 Per-BU session (opened when an admin views Done/Journal for a BU)
`GET https://account.accurate.id/api/open-db.do?id={accurate_bu_id}` with `Authorization: Bearer {access_token}` returns `session`, `host`, `licenseEnd` (`dd/mm/YYYY`). Store these on the BU with `accurate_session_expired` = licenseEnd (ISO date).
Posting is refused when the session is missing or expired.

### 9.4 Journal voucher post
`POST {host}/accurate/api/journal-voucher/bulk-save.do` with headers `Authorization: Bearer …`, `X-SESSION-ID: {session}`, `Content-Type: application/json`.
Body:
```json
{
  "data": [
    {
      "transDate": "dd/mm/YYYY",
      "number": "<code_voucher_lrd or code_voucher>",
      "description": "<fpd.ket> (dana)",
      "detailJournalVoucher": [
        { "accountNo": "<credit account code>", "amount": "<fpd.accurate_total>", "amountType": "CREDIT" },
        { "accountNo": "<item account code>", "amount": "<item.real_amount>", "amountType": "DEBIT", "memo": "<item.ket>" }
      ]
    }
  ]
}
```
Response `d[]` has one entry per voucher with `s` (success bool) and `d` (error messages). On success the FPD gets `journaled = 1`.

**Two journal paths exist:**
- **A. Direct from FPDs** (`GET /api/v1/save-journal?fpds[]=…&credit_account=<account id>`): one voucher per FPD; credit line is the chosen account (cash/bank), debit lines are the FPD items. Already-journaled FPDs are skipped.
- **B. Excel import** (`POST /api/v1/import-journal`, file + `bu_id`): rows grouped by `trans_date` + `no_journal`. Columns actually read by the controller: `no_journal, trans_date, ket, account_no, amount, amount_type (DEBIT|CREDIT), memo, dept_name`. Account codes must exist in `accounts.code` (not scoped to the BU). Description = `ket + " (dana)"`. Dates may be Excel serials (converted from 1899-12-30). The Accurate response is returned to the caller but does not update any FPD. A related spreadsheet exists at `public/template/template-realisasi.xlsx`; its columns were not verified against the importer.

### 9.5 Reference lookups (admin tooling)
- GL account list (`glaccount/list.do`, paginated 100 per page, 10 pages) and DB list / journal list / journal detail exist as **debug** routes (`/accurate/gl-account/{bu}`, `/accurate/db-list`, `/accurate/journal-voucher/{bu}`, `/accurate/detail-voucher/{bu}/{id}`) that `dd()` the raw response. Re-implement as proper admin utilities or drop them.

---

## 10. Notifications

### 10.1 Trigger
Every time a `status_histories` row is **created**, the observer `StatusHistoryActionObserver` runs.

### 10.2 Recipients (normal status)
Users where:
- `notifable_email = true` OR `notifable_wa = true`;
- the user is **not** the actor of the history row;
- the user holds a role (in any BU) that has a permission whose `title` equals the **new status code** (e.g. `"2"`), i.e. approvers of that step;
- the user belongs to the FPD's `dept_id`.

### 10.3 Recipients (rejected, status `99`)
Only the FPD creator (`fpds.user_id`), with the rejection reason `ket`.

### 10.4 Channels
- **Email** (`DataChangeEmailNotification`, subject `Notifikasi Pengajuan Dana`) — sent when `notifable_email` is true. Body text varies by (`ket` empty / filled) and (`status_label < 5` = request stage, `>= 5` = realisation stage) and links to `/admin/dana/fpd-processes/{id}` or `/admin/dana/lrds/{id}`.
- **WhatsApp** (`WhacenterNotification` via `WhacenterChannel`) — sent when `notifable_wa` is true and `no_hp` is set. Four message branches, all in Indonesian:
  1. No remark and status < 5: "… sudah diproses oleh *user* dan sekarang sedang *status*" + link to `/admin/dana/fpd-processes/{id}`.
  2. No remark and status ≥ 5: same text + link to `/admin/dana/lrds/{id}`.
  3. Remark present and status < 5: "… telah *action* oleh *user* dengan alasan *ket*" + process link.
  4. Anything else (remark present, status ≥ 5, which the code routes to a fallback): same as 3 with the LRD link.
  Footer "Salam, RAISA" is hard-coded text.

### 10.5 Gateway details
`WhacenterService` posts to `https://app.whacenter.com/api/send` with `device_id`, `number`, `message`. The `device_id` is **hard-coded** in the class (defect D-5). Odoo MUST read device id and token from `ir.config_parameter` or the environment.

### 10.6 Odoo implementation
- Use `mail.template` for email, or `mail.mail` with the same subject and body, and an `ir.cron`/queue for delivery.
- Implement WhatsApp as an `ir.config_parameter`-configured HTTP call behind a feature flag; send from a queued job, never inline in the request.

---

## 11. API and route inventory (for mapping to Odoo controllers)

All `/api/v1/*` routes require an authenticated session/token. Responses are JSON. Pagination param: `limit` (default 10). Search/filter params (see 11.2) are shared.

### 11.1 Routes
| Method & path | Purpose | Gate / scope |
| --- | --- | --- |
| `GET /abilities` | User abilities for UI | any user |
| `GET /locales/languages`, `GET /locales/messages` | i18n | any |
| `resource /permissions`, `/roles` | Permission & role admin | admin |
| `resource /users`, `GET /auth-bu`, `GET /update-user-survey` | User admin; BU list for current user | admin / self |
| `resource /bus` | BU admin | admin |
| `GET /budept`, `GET /budept-all` | Depts of a BU | any |
| `GET /busite` | Sites of a BU | any |
| `GET /buaccount`, `GET /deptaccount` | Accounts by BU / by dept | any |
| `GET /account/getBalance`, `/account/getMaxAmount`, `/account/getMaxAmountLrd` | Budget engine (Section 7) | any |
| `resource /depts`, `/sites`, `/partners` | Master data | admin/config |
| `resource /accounts`, `GET /listBu` | COA admin | `account_*` |
| `GET /listFpd`, `POST /fpds/media`, `GET /calendar`, `resource /fpds`, `resource /fpd-items`, `resource /status-histories` | **Legacy** FPD (Section 5.6) | global gates |
| `GET /detailFpd`, `GET /listFpdProcess`, `POST /fpd-processes/media`, `resource /fpd-processes` | **Request stage** (5.4) | `{BU}-fpd_*` |
| `GET /listLrd`, `POST /lrds/media`, `resource /lrds` | **Realisation** (5.5) | `{BU}-fpd_*` |
| `POST /import-journal`, `GET /listFpdDone`, `resource /fpd-dones` (index/show/destroy) | Journal import, done list | `{BU}-fpd_access` |
| `GET /accurate-token`, `GET /save-journal`, `resource /integrations` | Accurate | admin |
| `resource /cash-ins` | Cash-in CRUD (5.9) | `cash_in_*` |
| `resource /cash-in-projections` | Cash-in plan | `projection_*` |
| `resource /cash-out-projections`, `GET /cash-out-projections/export-xlsx` | Cash-out plan & export | `projection_*` |
| `POST /additional/massUpdate`, `resource /additional-limits` | Additional limits (5.11) | `adjustment_*` |
| `POST /adjustments/massUpdate`, `resource /adjustments-period`, `resource /adjustments-coa` | Adjustments (5.10) | `adjustment_*` |
| `GET /dashboard` | Dashboard (8.1) | any |
| `resource /dompet` | Opening balances | config |
| `GET /cashflow`, `GET /weekly-cashflow` | Cash flow (8.2) | `{BU}-fpd_access` |
| `GET/POST /password`, `POST /profile`, `POST /profile/destroy` | Account self-service | self |

Web (session) routes:
- `GET /admin/{any}` — SPA shell (auth).
- `GET /storage/private/{path}` — attachment download (auth.storage).
- `GET /accurate/get-token`, `/callback`, `/gl-account/{bu}`, `/db-list`, `/journal-voucher/{bu}`, `/detail-voucher/{bu}/{id}` — Accurate OAuth + debug tools.
- `GET/POST /old-media…` — one-off migration tool that moves legacy files to the new folder layout (`FPDMediaController`). Do not port unless data migration is needed.

### 11.2 List query convention (`HasAdvancedFilter`)
Every list endpoint accepts:
- `sort` (column whitelist per model), `order` (`asc|desc`), `limit`, `s` (global search: OR-contains over the model's filterable columns).
- `filter_match` (`and|or`) and `f[]` = `[{column, operator: "contains", query_1, query_2?}]`. Nested columns use `relation.column` (e.g. `bu.name`).
Odoo equivalent: `search()` with domain built from whitelisted fields; keep the same parameter names if an existing front end is reused.

### 11.3 Request payload conventions
- Dates in request payloads use `d-m-Y` (`config/project.php`). Parse with that format and store as ISO dates.
- Money is sent as numbers; display formats are `id-ID` (`.` thousands, `,` decimal), e.g. `number_format($x, 0, ',', '.')`.

---

## 12. Odoo implementation blueprint

### 12.1 Module
- Technical name: `dana_fpd`. Target **Odoo 20**. Manifest `depends`: `account`, `mail`, `web`, plus the OCA modules actually used after the 20.0 check in Section 0 (expected: `account_budget_oca`, and `account_fiscal_year` if fiscal years are used). Do not depend on Odoo Enterprise `account_budget`: OCA `account_budget_oca` is incompatible with it.
- Models extended via `_inherit` (no duplicate tables): `account.account` (`x_projection_lock`, dept link) and `crossovered.budget.lines` (planned amount per month, account, dept).
- Language: Python 3, XML views. Use `ir.attachment` for files, `ir.sequence` for numbering, `ir.cron` for reminders/exports, `mail.template` for mail, `ir.config_parameter` for secrets.

Suggested file tree:
```
dana_fpd/
  __manifest__.py
  models/
    dana_bu.py            # BU + Accurate session fields
    dana_dept.py
    dana_site.py
    dana_partner.py
    dana_account.py       # COA with projection_lock, dept m2m
    dana_bu_role.py       # BU ↔ user ↔ role (mirrors bu_role_user)
    dana_fpd.py           # request + state machine + code generation
    dana_fpd_line.py
    dana_status_history.py
    dana_budget.py        # max_amount / balance engine (Section 7)
    dana_cash_in.py       # + items, auto-COGS projections
    dana_projection.py    # cash-out & cash-in plans
    dana_adjustment.py
    dana_additional_limit.py
    dana_dompet.py
    dana_accurate.py      # OAuth + journal post (service, not a model)
    dana_notify.py        # whatsapp + email dispatch
  wizards/
    dana_journal_import.py   # Excel import
    dana_journal_post.py     # post selected FPDs to Accurate
  security/
    dana_security.xml     # groups, record rules
    ir.model.access.csv
  views/  (list/form/kanban/calendar/graph per model + menus)
  data/
    dana_sequences.xml, dana_mail_templates.xml, dana_crons.xml, dana_statuses.xml
  controllers/
    dana_api.py           # only if a JSON API is still required by external clients
  static/src/           # OWL components if a custom dashboard is needed
```

### 12.2 FPD model (skeleton — the agent should expand)
```python
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

FPD_STATUS = [
    ('0', 'Menunggu Persetujuan Leader'),
    ('1', 'Menunggu Persetujuan Direktur'),
    ('2', 'Mengetahui Finance Manager'),
    ('3', 'Menunggu Penjadwalan Finance'),
    ('4', 'Menunggu Proses Finance'),
    ('5', 'Confirm, Menunggu Realisasi'),
    ('6', 'Realisasi, Menunggu Persetujuan Leader'),
    ('7', 'Realisasi, Menunggu Proses Finance'),
    ('8', 'Konfirmasi Selisih oleh User'),
    ('9', 'Selesai'),
    ('99', 'Tidak Disetujui'),
]

class DanaFpd(models.Model):
    _name = 'dana.fpd'
    _description = 'Form Pengajuan Dana'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    code = fields.Char(readonly=True, copy=False, index=True)
    code_voucher = fields.Char()
    code_voucher_lrd = fields.Char(readonly=True, copy=False)
    name = fields.Char()
    ket = fields.Text()
    bu_id = fields.Many2one('dana.bu', required=True, index=True)
    dept_id = fields.Many2one('dana.dept', required=True, index=True)
    user_id = fields.Many2one('res.users', default=lambda s: s.env.user, required=True, readonly=True)
    transact_type = fields.Selection([('CASH', 'CASH'), ('TRANSFER', 'TRANSFER')], required=True)
    klasifikasi = fields.Selection([
        ('Operasional', 'Operasional'), ('Hutang_Supplier', 'Hutang Supplier'),
        ('Hutang_NonSupplier', 'Hutang NonSupplier'), ('COGS-MC', 'COGS - Material Cost'),
        ('COGS-LC', 'COGS - Labor Cost')], required=True)
    status = fields.Selection(FPD_STATUS, default='0', required=True, tracking=True, index=True)
    req_date = fields.Date(required=True)
    processed_date = fields.Date()
    realization_date = fields.Date()
    journaled = fields.Boolean(default=False, copy=False)
    line_ids = fields.One2many('dana.fpd.line', 'fpd_id')
    history_ids = fields.One2many('dana.status.history', 'fpd_id')
    lampiran_ids = fields.Many2many('ir.attachment', 'dana_fpd_lampiran_rel', 'fpd_id', 'attachment_id')
    bukti_transfer_ids = fields.Many2many('ir.attachment', 'dana_fpd_bukti_rel', 'fpd_id', 'attachment_id')
    total_amount = fields.Monetary(compute='_compute_totals', store=True)
    total_real_amount = fields.Monetary(compute='_compute_totals', store=True)
    currency_id = fields.Many2one('res.currency', default=lambda s: s.env.company.currency_id)

    def _log_status(self, status, user=None):
        self.env['dana.status.history'].create({
            'fpd_id': self.id, 'status': status, 'user_id': (user or self.env.user).id})

    def action_approve(self, role):
        """role: 'leader' | 'direktur' | 'finance' — the caller's BU role. Mirrors 5.4."""
        self.ensure_one()
        s = int(self.status)
        if s >= 9:
            raise UserError(_('Dokumen sudah final.'))
        shortcut = ((self.status == '0' and role == 'direktur') or
                    (self.status == '1' and role == 'finance') or
                    (self.status == '5' and role == 'leader'))
        if shortcut:
            new = s + 2
            self.write({'status': str(new)})
            self._log_status(str(new - 1)); self._log_status(str(new))
        else:
            self.write({'status': str(s + 1)})
            self._log_status(str(s + 1))

    def action_reject(self):
        for rec in self.filtered(lambda r: int(r.status) < 9):
            rec.status = '99'
            rec._log_status('99')
```
Notes for the agent:
- Replace the simple `action_approve` with the **per-stage approver matrix the user confirms** (Section 13, Q1). The skeleton only reproduces the legacy rules.
- `code` generation (5.1) and voucher generation (5.2) must be `@api.model_create_multi` hooks; use `ir.sequence` per (BU, year-month).
- Recompute totals on line change; never let the client set `status` directly (defect D-2).

### 12.3 Budget engine (skeleton)
Implement `max_amount(account, date, dept)` as a method on `account.account` (inherited) that performs the sums of 7.1. Sources:
- projection: OCA `crossovered.budget.lines` (planned amount per account, month, analytic/dept) instead of a custom `dana.projection` table. If `account_budget_oca` cannot be used on 20.0, fall back to a custom `dana.projection` with the same fields.
- actual, adjustments, additional limits: `read_group` on `dana.fpd.line`, `dana.adjustment`, `dana.additional.limit`.
Add SQL indexes on `(account_id, dept_id, month)`. Server-side only (see D-21).

### 12.4 Lines
Use `One2many` with `(0,0,…)`, `(1,id,…)`, `(2,id)` commands instead of delete-and-recreate (legacy behaviour, see D-10).

### 12.5 Security
- `ir.model.access.csv`: grant `dana_user` read/write on FPD and lines; grant `dana_admin` full access on master data.
- `ir.rule` on `dana.fpd`: `['&', ('bu_id', 'in', user.dana_bu_ids.ids), ('dept_id', 'in', user.dana_dept_ids.ids)]` (plus admin bypass).
- Approve/reject buttons visible only to the matching role of the BU (`dana.bu.role` lookup in the view domain and in the method).

### 12.6 Views and menus (mirror the SPA)
Menu tree (keep the same Indonesian labels):
- **Dashboard**
- **Dana** → *Pengajuan Dana* (FPD list/form), *Realisasi / LRD*, *Done & Journal*.
- **Cashflow** → *Projections* (cash-out, cash-in), *Additional Limit*, *Adjustment Period*, *Adjustment COA*, *Cash In*, *Weekly Cashflow*, *Calendar*.
- **Config** → *BU*, *Dept*, *Site*, *Partner*, *Account (COA)*, *Dompet*.
- **User Management** → *Users*, *Roles*, *Permissions*, *Accurate Token*.

Each FPD form: header (code, names, dates, status statusbar), notebook: *Items* (line tree with `amount`, `real_amount`, `site_id`, `ket`, `source_amount` as a computed field), *Lampiran*, *Bukti Transfer*, *History*. Buttons: *Setujui* (approve), *Tolak* (reject), *Realisasi*, *Selesaikan tanpa realisasi* (approve=2), per role.

### 12.7 Cron and background jobs
- `ir.cron` nightly: refresh Accurate token (`expire_date` ≤ 7 days → refresh); mark `status = expired` on integrations.
- `ir.cron` daily: remind approvers of FPDs waiting more than N days (new feature; optional).
- Notifications dispatched via `queue_job` if available, else from `mail.mail` queue.

### 12.8 Reports and exports
- Cash-out projection export: XLSX via `xlsxwriter` (`projection` by account × month, optional dept filter).
- FPD list: `tree` view with export.

---

## 13. Open decisions (surface these to the user before implementing)

| # | Question | Why it matters |
| --- | --- | --- |
| Q1 | Who may approve each status (0–8) and realisation status (5–8)? | Current code only enforces 3 shortcut rows; everything else is open to any user with `fpd_edit`. |
| Q2 | Keep the legacy `/fpds` endpoint, or only `fpd-processes` and `lrds`? | Affects which rules are "current". |
| Q3 | **Answered:** Odoo 20 with OCA accounting addons. Still open: whether the OCA `20.0` branches needed exist on the server (Section 0). | Decides which OCA modules are dependencies. |
| Q9 | Department: use the native analytic account, or a custom `dana.dept` model? | Budget (7) is per dept, so the choice shapes the whole engine. |
| Q4 | Single currency (IDR) or multi-currency? | Budget engine assumes one currency. |
| Q5 | Accurate: keep the Accurate journal integration or replace with native accounting? | Determines whether Section 9 is needed. |
| Q6 | WhatsApp gateway: keep Whacenter (new device id via config) or drop? | Section 10. |
| Q7 | Should the old `/fpds` `Gate` checks (global role `hasRole`) be replaced by BU-scoped roles everywhere? | Current code mixes both. |
| Q8 | Data migration: import existing FPDs/accounts from the current database? | Needs the real schema dump (not in repo). |

Do not answer these silently. Ask the user, state the default you will use if they do not answer, and continue with the rest.

---

## 14. Acceptance scenarios (the Odoo build must reproduce these)

1. **Create as leader:** leader creates FPD in BU `ABC`, dept `D1`, with one line. Result: `status = '1'`, two history rows (`'0'`, `'1'`), `code` = `ABC` + `D1` code + `YYMM` + `001`, `code_voucher` = `BKK/ABC/{MMYYYY}/{id}` if blank.
2. **Create as staff:** same but staff → `status = '0'`, one history row.
3. **Budget block:** account with `projection_lock = true`, projection 100, actual out 60 (other FPDs), line amount 50 → `max = 40`, so 50 is rejected with the Indonesian message. Line amount 40 is accepted.
4. **Budget with adjustment:** add an approved (`status 9`) adjustment `type 2` from account A to B amount 20 in same month → A's max drops by 20 (`adj_out`), B's max rises by 20 (`adj_in_coa`).
5. **Shortcut approval:** FPD at `status '0'` approved by a user with role `direktur` → `status '2'`, history `'1'` and `'2'`.
6. **Reject:** approve=0 on any status < 9 → `'99'`, creator gets a rejection notification with `ket`; `99` lines are excluded from budget usage.
7. **Skip realisation:** FPD in request stage (e.g. `'4'`) receives `approve = "2"` → `status '9'`, all `real_amount = amount`, `code_voucher_lrd` set (process controller copies `code_voucher`; see D-3).
8. **Realisation:** status `'5'` with `real_amount` entered; leader approves → `'7'`; `code_voucher_lrd = JV/{BU}/{MMYYYY}/{id}`; difference = total_amount − total_real_amount.
9. **Journal post:** Done FPD (`status 9`) posted to Accurate with credit = credit account, debits = lines; success sets `journaled = true`.
10. **Cash-in contract:** cash-in `transaction_type = 1`, amount 1,000,000, `mc_percentage = 40`, `lc_percentage = 20` → projections 400,000 (COGS-MC) and 200,000 (COGS-LC) with `date = cash_in.date`.
11. **Dashboard:** with an open cash-in of 500 (no payments) and an FPD in `status 0` for 100 (`Operasional`), `cash_in.unrealized = 500`, `cash_out.unrealized = 100`.
12. **Scoping:** user with dept `D1` cannot see FPDs of dept `D2` in the same BU.

---

## 15. Defects — do NOT copy

| ID | Location | Problem | Required behaviour in Odoo |
| --- | --- | --- | --- |
| D-1 | `app/Jobs/SendEmail.php` | Uses undefined `$data` and `Notification` facade not imported. Job is dead code. | Implement notification dispatch once, properly queued. |
| D-2 | `FpdProcessApiController::update`, `UpdateFpdRequest` | `status` is accepted from the client through `validated()` and mass-assigned before approval logic runs. | Status changes only via approval actions. |
| D-3 | `FpdProcessApiController::update` vs `FpdApiController` | `approve=2` sets `code_voucher_lrd` in one controller and not the other. | Single rule: set `code_voucher_lrd` when realisation is confirmed. |
| D-4 | `LrdApiController::update` | Shortcut `(status 0, leader) → 2` and `(status 1, leader) → 3` look inconsistent with the request flow. | Confirm the matrix (Q1) before porting. |
| D-5 | `WhacenterService` | Hard-coded `device_id` and base URL in code. | Read from `ir.config_parameter`. |
| D-6 | Done list `status >= 9` | Includes `99` (rejected) because the comparison is on a string column. | Use `status = 9` or explicit `IN ('9')` for "Done". |
| D-7 | `IntegrationApiController`, `AccurateController` | `refresh_token` stored, never refreshed. Token expiry set to now + 20 days without checking Accurate's real expiry. | Implement refresh and read real expiry from the token response. |
| D-8 | `CashInApiController::store` | Projection `dept_id` = `$cashIn->bu->depts->first()->id`; crashes if BU has no dept; arbitrary dept. | Require the dept or use a configurable default. |
| D-9 | `generateCode` | Race condition: two requests in the same month can get the same number. | Use a DB sequence / lock. |
| D-10 | Line updates | Delete-and-recreate of all lines on each save. Breaks audit and any external reference to line ids. | Update in place. |
| D-11 | `IntegrationApiController::saveJournalVoucher` | Builds `$params['data'][$x]` with the loop index over *all* FPDs but skips journaled ones → gaps in the array → JSON becomes an object instead of a list, which Accurate may reject. | Build a dense list of only the posted FPDs and map responses by their own position. |
| D-12 | `IntegrationApiController::saveJournalVoucher` | Posts any FPD id passed in `fpds[]` regardless of status; the credit is `accurate_total` (sum of `real_amount`), so unrealised or rejected FPDs can be journaled. | Only post FPDs with `status = 9`. |
| D-13 | `DashboardApiController::summary` | Wraps `CashIn::getSumUnrealized` in a `self::where('status', 0)->exists()` guard that adds a query and changes nothing. | Implement as a plain query. |
| D-14 | `AccountApiController::getOldBalance` | Calls `Account::getProjection`/`getCashOutActual` with one argument where two are required, so it throws. Marked `unused`. | Do not port. |
| D-15 | `AccountApiController::getMaxAmount` | `FpdItem::find('id', $request->fpd_item_id)` passes `'id'` as the id, so it returns null and then reads `->amount` on null. | Use `browse()`/`search` with the correct domain. |
| D-16 | `app/Observers/FpdActionObserver.php` | Empty class, not registered in any provider. | Remove. |
| D-17 | `WhacenterNotification` / `DataChangeEmailNotification` | `ShouldQueue` but `QUEUE_CONNECTION=sync` by default → notifications run inside the HTTP request and a gateway failure can break the save. | Use an async queue for all notifications. |
| D-18 | Debug routes `/accurate/*` (`dd()`) | Print raw Accurate responses and dump data to the browser. | Remove or restrict to admins without `dd()`. |
| D-19 | Secrets | The Whacenter `device_id` is committed in code (D-5). Accurate values in `config/accurate.php` are empty placeholders; `docker/.env.example` has `change-me` placeholders. | Keep real values out of the repository; store them in Odoo parameters. |
| D-20 | Schema not in repo | Migrations for current tables were deleted (last present at `68a53d4^`, dated 2023, older than the models). | Obtain the production schema dump before writing Odoo models (Q8). |
| D-21 | `StoreFpdRequest`, `UpdateFpdRequest`, `UpdateLrdRequest` | Budget limit check reads `source_amount` and `projection_lock` from a client-sent `validation` array. A client can send `projection_lock: false` or a larger `source_amount`. | Compute the limit on the server from the account and dates. |
| D-22 | `DashboardApiController::dataCashOut` | Monthly "actual" sums FPD lines by `processed_date` with no status filter, so rejected (`99`) and unprocessed requests are counted. | Use the same status rule as the budget engine (`0 <= status < 10`) or document the difference. |

---

## 16. Non-functional requirements

- **Auditability:** every status change, every budget-affecting edit (adjustment, additional limit, projection) must be recorded with user and timestamp (history tables already do this).
- **Security:** attachments are only downloadable by authorised users; tokens never leave the server; all forms CSRF-protected (Odoo default).
- **Performance:** budget engine runs per line on the form; target < 300 ms per call on a month of data. Use indexed `read_group`.
- **Localisation:** UI labels in Indonesian (keep the strings in Section 4); number format `id-ID`; date format `dd-mm-yyyy` in views.
- **i18n:** all user-facing strings through `_()`.

---

## 17. Glossary of code-to-domain mapping (quick reference)

| Laravel | Odoo (suggested) |
| --- | --- |
| `Fpd` (`fpds`) | `dana.fpd` |
| `FpdItem` (`fpd_items`) | `dana.fpd.line` |
| `StatusHistory` (`status_histories`) | `dana.status.history` |
| `Account` (`accounts`) | `account.account` (inherited, core Odoo 20) |
| `CashOutProjection` / `CashInProjection` | OCA `crossovered.budget.lines` (fallback: `dana.projection`) |
| `Journal` / Accurate voucher | `account.move` (core) + Accurate client |
| `Dept`, `Site`, `Partner`, `Bu` | `dana.dept`, `dana.site`, `dana.partner`, `dana.bu` |
| `BuRoleUser` (`bu_role_user`) | `dana.bu.role` |
| `CashIn`, `CashInItem` | `dana.cash.in`, `dana.cash.in.item` |
| `CashOutProjection`, `CashInProjection` | `dana.projection.out`, `dana.projection.in` |
| `Adjustment` | `dana.adjustment` |
| `AdditionalLimit` | `dana.additional.limit` |
| `Dompet` | `dana.dompet` |
| `Integration` | `dana.accurate.config` (`res.config.settings` + `ir.config_parameter` for secrets) |
| `Journal` (import staging) | `dana.journal.import` (transient) |
| Media `fpd_lampiran` / `fpd_bukti_transfer` | `ir.attachment` many2many on `dana.fpd` |
| `Gate::define('{BU}-…')` | `dana.bu.role` + `ir.rule` + method checks |
| Observer → mail/WhatsApp | `write()` override on status + `mail.template` / queued job |

---

## 18. Definition of done for the Odoo addon

- [ ] All status codes in Section 4 exist with the exact labels.
- [ ] Code and voucher generation match Section 5.1–5.2 (verified by scenario 1).
- [ ] Approval transitions match 5.4 and 5.5, with the matrix confirmed by the user (Q1).
- [ ] Budget engine matches Section 7 exactly (scenarios 3–4).
- [ ] Cash-in contract auto-projections match 5.9 (scenario 10).
- [ ] Dashboard summary matches 8.1 (scenario 11).
- [ ] Journal post to Accurate works end-to-end with refresh-token support (Section 9; scenario 9).
- [ ] Notifications sent to the recipients in 10.2–10.3 (scenario 6), async, configurable.
- [ ] BU + dept scoping enforced by record rules (scenario 12).
- [ ] No secret in code; all defects D-1 … D-19 addressed or explicitly rejected with the user's agreement.
- [ ] Odoo tests (`TransactionCase`) cover scenarios 1–12.
