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
| QA-005 | `dana` | 2026-12-10 | Approve leader stage with several users in the finance/director groups | Activity assigned to the configured finance/director user, not to admin/root | passing | `test_department_head_then_division_head`, `test_director_only_for_flagged_division` | 2026-12-11 |
| QA-006 | `pkab` | 2026-12-23 | Create requests in January and February in one division (Odoo opens a yearly date range on the sequence) | The counter restarts every month: `TDV/2701/002`, then `TDV/2702/001` (was `TDV/2702/003`) | passing | `test_number_counter_restarts_every_month` | 2026-12-23 |
| QA-007 | `pkab` | 2026-12-23 | As requester, write `stage = done` on an own request through the API | Refused; only the workflow changes the stage (was accepted, skipping every approval) | passing | `test_requester_cannot_set_the_stage` | 2026-12-23 |
| QA-008 | `pkab`, `pkab_marketlist` | 2026-12-23 | As requester, call `action_to_funding`, `action_to_buying` or `action_reject` on an own request through the API | Refused; purchasing only (the buttons were only hidden in the form) | passing | `test_requester_cannot_do_purchasing_steps` | 2026-12-23 |
| QA-009 | `pkab` | 2026-12-23 | Change the purpose or vendor of a closed request | Refused; closed requests are locked | passing | `test_closed_request_is_locked` | 2026-12-23 |
| QA-010 | `pkab` | 2026-12-23 | Validate a marketlist receipt as a warehouse user without PKAB or purchase rights | The marketlist closes (it stayed in `buying`: the linked request was looked up with the user's own rights) | passing | `test_receipt_by_a_warehouse_user_closes_the_marketlist` | 2026-12-23 |
| QA-011 | `dana` | 2026-12-24 | Create cash requests in January and February in one division | The counter restarts every month: `RSL/2702/001` (it continued January's number: Odoo opens a yearly range) | passing | `test_request_number_restarts_every_month` | 2026-12-24 |
| QA-012 | `dana`, `pkab` | 2026-12-24 | Change a yearly counter to a monthly one in a month that already has numbers | Numbering continues after them, without duplicates (`number_next` is ignored when a range is created; `number_next_actual` is needed). Found before release in `dana`; `pkab` 20.0.1.3.0 to 20.0.1.4.1 had it without effect on RUKUN | passing | `test_yearly_counter_from_before_continues_without_duplicates`, `test_yearly_counter_from_before_continues` | 2026-12-24 |
| QA-013 | `pkab` | 2026-12-25 | As requester, change, add or delete items after the request was submitted or approved | Refused; the requester edits items in the draft only, purchasing until buying (the approved quantity could be changed after the approval) | passing | `test_requester_edits_items_in_the_draft_only` | 2026-12-25 |
| QA-014 | `pkab_marketlist` | 2026-12-25 | As requester, create a marketlist in the form | The product can be chosen and fills in name and unit (the column was only visible to purchasing, but a product is required: no requester could save a marketlist) | passing | `test_requester_creates_a_marketlist_in_the_form` | 2026-12-25 |
| QA-015 | `pkab` | 2026-12-25 | As requester, delete an item from an own draft | The item is deleted (access error: no delete right on items) | passing | `test_requester_deletes_a_draft_item` | 2026-12-25 |
| QA-016 | `pkab` | 2026-12-25 | Cancel the purchase order of a request, then create an RFQ again | A new order with the same items (refused with 'already have an RFQ': the request stayed in `buying` forever) | passing | `test_cancelled_order_can_be_ordered_again` | 2026-12-25 |
| QA-017 | `pkab`, `pkab_marketlist` | 2026-12-25 | Receive less than ordered and choose 'No Backorder' | Nothing is left to receive, so the request moves on (it stayed in `buying` forever) | passing | `test_short_delivery_without_backorder_moves_on`, `test_short_delivery_without_backorder_closes` | 2026-12-25 |
| QA-018 | `pkab` | 2026-12-25 | As requester, duplicate a submitted or closed request | A new draft with the same items, a new number, today's date (refused: the stage was copied too) | passing | `test_duplicate_starts_as_a_draft` | 2026-12-25 |
| QA-019 | `pkab`, `pkab_marketlist` | 2026-12-25 | Create a marketlist from the Marketlists menu | Number from the marketlist series, `RSS/ML/2612/001` (it took one from the item series: the type is a default of the form and the numbering did not look at it) | passing | `test_requester_creates_a_marketlist_in_the_form` | 2026-12-25 |

## Acceptance scenarios (automated)

| ID | Scenario | Expected result | Test |
| --- | --- | --- | --- |
| QA-A01 | Submit a draft request | Status `Waiting for Department Head`; activity on the department head | `test_submit_assigns_department_head_activity` |
| QA-A02 | Senior Living (no director), department head then division head approve | Status jumps to `Waiting for Finance Manager` | `test_department_head_then_division_head`, `test_director_only_for_flagged_division` |
| QA-A03 | Corporate division (director flag on), leader and division head approve | Status `Waiting for Director`; director approval moves to finance manager | `test_director_only_for_flagged_division` |
| QA-A04 | Finance confirms the transfer | Advance entry posted: debit Employee Advance, credit Bank/Cash; status `Waiting for User Realization` | `test_full_flow_with_refund` |
| QA-A05 | Realization spent less than the advance | Settlement: debit Expense + debit Bank (refund), credit Employee Advance | `test_full_flow_with_refund` |
| QA-A06 | Realization spent more than the advance | Settlement: debit Expense, credit Employee Advance + credit Bank (reimbursement) | `test_settlement_reimburses_overrun` |
| QA-A07 | Close a settled request | Status `Done`; record cannot be modified or deleted | `test_done_request_is_locked` |
| QA-A08 | Submit realization without a receipt | Blocked with a validation error | `test_realization_requires_receipt` |
| QA-A09 | Leader rejects, requester resets | Status `Rejected` then `Draft`; rejection reason cleared | `test_reject_and_reset` |
| QA-A10 | Requester or another department's leader approves | Blocked with an access/user error | `test_requester_cannot_approve`, `test_leader_cannot_approve_other_department`, `test_division_head_cannot_approve_other_division` |

## Acceptance scenarios added in the approval rework (2026-12-11)

| ID | Scenario | Expected result | Test |
| --- | --- | --- | --- |
| QA-A11 | Department head is the requester | Own stage skipped; request goes to the division head | `test_department_head_request_skips_own_stage` |
| QA-A12 | Division head is the requester | Both head stages skipped; request goes to finance manager | `test_division_head_request_skips_own_stages` |
| QA-A13 | Department has no manager | Falls back to the nearest manager above (division head) | `test_department_without_manager_falls_back_to_division_head` |
| QA-A14 | Director is also the Corporate division head | Director stage skipped (same person already approved) | `test_director_step_skipped_when_division_head_is_director` |
| QA-A15 | Department manager changed | Approver on open requests updates | `test_changing_department_manager_updates_approver` |
| QA-A16 | Department head sees only own department's requests | Other department's requests hidden | `test_department_head_sees_only_own_department` |
| QA-A17 | Division head sees only own division's requests | Other division's requests hidden | `test_division_head_sees_division_requests` |
| QA-A18 | Each approval stage is an om_approval request | Stage approved by its approver; refusal rejects the request | `test_refusal_by_approver_rejects_request` |
| QA-A19 | Dana rejects while a stage is open | Open approval request cancelled | `test_reject_by_dana_cancels_open_approval` |
| QA-A20 | Submit over the department's planned budget | Blocked with "Budget exceeded" | `test_budget_blocks_request_over_planned` |
| QA-A21 | Earlier request rejected, then submit again within budget | Second request accepted | `test_rejected_request_frees_budget` |
| QA-A22 | Department with no budget line submits | Blocked with "No budget covers" | `test_department_without_budget_is_blocked` |
| QA-A23 | Department renamed | Its analytic account name follows | `test_department_gets_analytic_account` |
| QA-A24 | Adjustment submitted by a department head | Division head approves, then Director; status `Approved` | `test_adjustment_chain_division_head_then_director` |
| QA-A25 | Division head is the requester | Division head stage skipped; goes to Director | `test_adjustment_skips_division_head_when_requester` |
| QA-A26 | Retired in 20.0.1.24.0: adjustment between departments of different divisions | An adjustment has one department, so it cannot cross divisions; see QA-A55 and QA-A56 | `test_adjustment_department_must_be_accessible` |
| QA-A27 | Approved adjustment moves budget into a department | Request previously over budget is accepted | `test_approved_adjustment_frees_budget` |
| QA-A28 | Request with two items on two accounts | Total is the sum; settlement debits each item's own account | `test_multi_line_totals_and_settlement_per_account` |
| QA-A29 | Create a request | Payment voucher `BKK/…` generated; a typed voucher is kept; status history records each change | `test_voucher_numbers_and_status_history` |
| QA-A30 | Leader approves the realization | Realization voucher `JV/…` generated | `test_realization_voucher_on_approval` |
| QA-A31 | Requester edits items after submit | Blocked; items fixed once out of draft (only realized amounts change in realization) | `test_items_locked_after_submit` |
| QA-A32 | Realized amount above the department budget | Realization blocked with a budget error | `test_realization_over_budget_is_blocked` |
| QA-A33 | Additional limit submitted | Approval is by the Director only | `test_additional_limit_is_director_only` |
| QA-A34 | Approved additional limit for the month | Request over the planned budget is accepted | `test_approved_additional_limit_raises_budget` |
| QA-A35 | Earlier request realized below its requested amount | Budget counts the realized amount; a later request that fits the spent amount is accepted | `test_realized_request_counts_at_real_amount` |
| QA-A36 | Item shows planned budget and budget left | Planned and left include other open requests and this request's items on the account | `test_item_shows_planned_and_left_budget` |
| QA-A37 | Request dated outside any budget, then processed in a budgeted month | Submit blocked until the processed date is in the budget period; then accepted | `test_processed_date_decides_budget_period` |
| QA-A38 | Retired in 20.0.1.28.0: realized amount above requested was blocked | Now allowed within the account budget; see QA-A60. Above the budget it is blocked | `test_realized_above_requested_is_allowed_within_budget`, `test_realization_over_budget_is_blocked` |
| QA-A39 | Request numbering | `<dept code>/YYMM/NNN`, restarts each month per department | `test_request_numbered_per_department_and_month` |
| QA-A40 | Department without Dana code | Request cannot be created until the code is set | `test_missing_dana_code_blocks_request` |
| QA-A41 | Two COAs for one department: one COA over budget while the other has room | Blocked on the COA over budget | `test_budget_per_coa_blocks_one_coa_even_when_another_has_room` |
| QA-A42 | Requester creates or changes a request for another user | Blocked | `test_requester_cannot_create_or_change_for_another_user` |
| QA-A43 | Request date before today | Blocked; today and future dates accepted | `test_request_date_cannot_be_before_today` |
| QA-A44 | Non-finance user sets the processed date | Blocked; finance can set it | `test_only_finance_sets_processed_date` |
| QA-A45 | Item COA picker for a department | Only COAs budgeted for the department on the budget date are offered; a department without a budget offers none | `test_item_coas_follow_department_budget` |
| QA-A46 | Requester (not Accounting) creates and submits a request | Works without journal access (the default journal is looked up with elevated rights) | `test_requester_can_create_and_submit_without_journal_access` |
| QA-A47 | Approval buttons and links on the request form | Only Refuse (for the current approver) remains; requester, department and approver do not open their records | `test_form_has_no_reject_button_and_no_links_on_people` |
| QA-A48 | Finance processes without a processed date | Blocked | `test_process_needs_processed_date`, `test_processed_date_is_the_only_process_date` |
| QA-A49 | Finance processes without realization | Payment posted (balanced), request done, realized equals requested | `test_process_without_realization_marks_done` |
| QA-A50 | Finance processes with realization | Cash advance paid; request waits for realization | `test_process_with_realization_opens_realization` |
| QA-A51 | Submit Realization permission | Only the requester or their department head can submit; the button is hidden from others | `test_only_requester_or_leader_can_submit_realization`, `test_submit_realization_button_hidden_from_finance` |
| QA-A52 | Cancel button on the request form | Removed; Reject covers it | `test_form_has_no_cancel_button` |
| QA-A53 | Request list default filter | Opens on Active; done and rejected are hidden | `test_request_list_opens_on_active_filter` |
| QA-A54 | Adjustments and limits: role | Only department heads and above can create or submit | `test_requester_must_be_leader_and_self` |
| QA-A55 | Budget adjustment: COA-to-COA | Moves budget between accounts and periods of one department; a move to the same account and period is refused; accounts must be budgeted for the department | `test_adjustment_needs_another_account_or_period`, `test_adjustment_only_uses_budgeted_accounts`, `test_approved_adjustment_frees_budget` |
| QA-A56 | Department choice | A department head sees only their own and the departments they head; the Director and finance see all | `test_department_choice_limited_to_own_departments`, `test_adjustment_department_must_be_accessible` |
| QA-A57 | Finance view-only on adjustments and limits | Finance manager and staff can read, cannot create; plain users cannot see them | `test_finance_views_adjustments_and_limits_but_cannot_create`, `test_plain_user_cannot_see_adjustments_or_limits` |
| QA-A58 | Difference during realization | Shows requested minus realized while the requester realizes (RSL/2612/004: 150,000 requested, 200,000 spent, difference -50,000) | `test_difference_shows_while_requester_realizes` |
| QA-A59 | Realized amount entry | The requester can enter realized amounts in the item list during realization; other item fields stay locked | `test_requester_can_edit_realized_amount_in_form` |
| QA-A60 | Realized above requested | Allowed when the realized spend fits the account budget (RSL/2612/004: 150,000 requested, 170,000 realized on Phone & Internet) | `test_realized_above_requested_is_allowed_within_budget` |
| QA-A61 | Refused realization | Refusal by the realization approver returns the request to the requester with amounts kept; refusal in earlier stages still rejects | `test_refused_realization_goes_back_to_requester`, `test_refusal_by_approver_rejects_request` |
| QA-A62 | Realization items | Requester changes item name and account, adds and removes items; the requested amount stays fixed; at least one item remains | `test_realization_items_can_be_changed_added_and_removed` |
| QA-A63 | Zero realization | Realization submitted at zero needs no receipt | `test_zero_realization_can_be_submitted_without_receipt` |
| QA-A64 | Department head processes realization | The department head of the request can add, change and remove its items; another department head cannot | `test_department_head_can_process_realization_items_on_behalf` |
| QA-A65 | Currency format in messages | Budget and realization messages show amounts as Rp 1.002.000.000 | `test_money_in_messages_uses_currency_format` |
| QA-A66 | Over budget on several accounts | One message lists every over-budget account with the amount over | `test_every_over_budget_account_is_listed` |
| QA-A67 | Budget adjustment routes | Account to account (same period) or period to period (same account); mixing is refused | `test_period_adjustment_moves_between_periods_of_one_account`, `test_adjustment_routes_cannot_be_mixed` |
| QA-A68 | Adjustment form by type | Period shows account, period from and period to; Account shows account from, account to and one period; periods are whole months | `test_account_move_shares_one_period` |

### QA run record

| Date | Module version | Fresh install (`qa_dana`) | RUKUN upgrade (`-u dana`) |
| --- | --- | --- | --- |
| 2026-12-11 | 20.0.1.2.0 | pass: 21 tests, 0 failed, 0 error(s) | pass: exit 0, no errors after restart |
| 2026-12-11 | 20.0.1.3.0 (om_approval per stage) | pass: 23 tests, 0 failed, 0 error(s) | pass: exit 0, no errors after restart |
| 2026-12-11 | 20.0.1.4.0 (department analytic + budget check) | pass: 27 tests, 0 failed, 0 error(s) | pass: exit 0; migration backfilled 7 departments |
| 2026-12-11 | 20.0.1.5.0 (budget adjustments) | pass: 31 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-11 | 20.0.1.6.0 (request items, per-item budget and settlement) | pass: 32 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN had 0 requests, no data migration needed |
| 2026-12-11 | 20.0.1.7.0 (Phase 1: BKK/JV numbers, history, documents) | pass: 34 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-11 | 20.0.1.8.0 (item locks, budget check on realization) | pass: 36 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-11 | 20.0.1.9.0 (additional limits) | pass: 38 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-11 | 20.0.1.10.0 (realized requests count at real amount) | pass: 39 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-11 | 20.0.1.11.0 (budget planned and left shown on each item) | pass: 40 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-11 | 20.0.1.12.0 (budget month uses processed date when set) | pass: 41 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-13 | 20.0.1.13.0 (realized cap per COA; request numbers per department) | pass: 43 tests, 0 failed, 0 error(s) | pass: exit 0; departments on RUKUN have no Dana code yet |
| 2026-12-13 | 20.0.1.14.0 (request number padding 3) | pass: 43 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-13 | 20.0.1.15.0 (request search filters, grouping by budget month, indexes) | pass: 43 tests, 0 failed, 0 error(s); views validated on install | pass: exit 0 |
| 2026-12-14 | 20.0.1.16.0 (request numbers per division; real org seed) | pass: 43 tests, 0 failed, 0 error(s) | pass: exit 0; seed run on RUKUN |
| 2026-12-14 | 20.0.1.17.0 (budget per COA; seed budgets 5 COAs per department) | pass: 44 tests, 0 failed, 0 error(s) | pass: exit 0; seed rerun on RUKUN |
| 2026-12-14 | 20.0.1.18.0 (request form rules: requester locked, date not in the past, processed date for finance, hidden heads and director, no bank group) | pass: 47 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-14 | 20.0.1.19.0 (item COAs limited to the department budget) | pass: 48 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-14 | 20.0.1.20.0 (classification removed; requester can create without journal access) | pass: 49 tests, 0 failed, 0 error(s) | pass: exit 0; noval create and submit checked on RUKUN |
| 2026-12-14 | 20.0.1.21.0 (Reject button removed; no links on requester, department, approver) | pass: 50 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-14 | 20.0.1.22.0 (finance process date; process popup with realization choice; payment without realization marks done) | pass: 53 tests, 0 failed, 0 error(s) | pass: exit 0 |
| 2026-12-14 | 20.0.1.23.0 (finance process date removed: processed date used; Submit Realization only for requester and department head) | pass: 56 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.23.0 (Cancel button removed; Reject covers it) | pass: 57 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.23.0 (request list opens on Active filter: done and rejected hidden) | pass: 58 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.23.0 (finance button renamed "Close Request") | pass: 58 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.24.0 (budget adjustments COA-to-COA within one department; adjustments and limits for department heads and up; requester fixed to self; departments and accounts limited to the user) | pass: 62 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.25.0 (finance manager and staff view-only on adjustments and limits; Companies menu for system only) | pass: 64 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.26.0 (difference shown while the requester realizes; stored values recomputed on RUKUN) | pass: 65 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded and difference recomputed |
| 2026-12-14 | 20.0.1.27.0 (requester can enter realized amounts in the form; other item fields locked outside draft) | pass: 66 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.28.0 (realized spend may exceed the requested amount; budget is checked per account and period) | pass: 66 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.29.0 (refused realization goes back to the requester; refusal in earlier stages still rejects) | pass: 67 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.30.0 (realization: change item name and account, add and remove items, keep at least one; zero realization allowed without receipt) | pass: 69 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.31.0 (department head processes realization on behalf: items can be added, changed and removed on their requests) | pass: 70 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.32.0 (amounts in budget and realization messages use currency format) | pass: 71 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.33.0 (whole amounts shown without decimals, e.g. Rp 1.002.000.000) | pass: 71 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.34.0 (over-budget message lists every over-budget account with the amount over) | pass: 72 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.35.0 (budget adjustment: account to account or period to period, chosen by type, not mixed; approval section removed from the adjustment form) | pass: 74 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.36.0 (adjustment form: type toggle shows only the fields of that route; periods snap to whole months) | pass: 74 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.37.0 (period fields are month pickers; day stored as the 1st) | pass: 74 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded; picker not checked in the browser |
| 2026-12-14 | 20.0.1.38.0 (adjustment reason field shows its label again) | pass: 74 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-14 | 20.0.1.39.0 (additional limit: month picker stored on the 1st; reason label shown; approval section removed from the form) | pass: 75 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded |
| 2026-12-15 | 20.0.1.41.0 (explicit search views for adjustments and limits; department search-box restriction attempted and reverted: the search lookup does not pass the field context in Odoo 20) | pass: 75 tests, 0 failed, 0 error(s) | pass: exit 0; RUKUN upgraded; search-box lookup still lists all departments (left as is by decision) |
| 2026-12-21 | Install core `purchase`, `stock` (auto: `purchase_stock`) and Odoo Mates `om_stock_barcode` (groundwork for PKAB, see `docs/PKAB_IMPLEMENTATION_PLAN.md`); no custom code changed | pass: `qa_purchase_stock` fresh `-i dana,purchase,stock,om_stock_barcode`, tags `/dana,/om_stock_barcode`: 75 tests, 0 failed, 0 error(s) (`om_stock_barcode` ships no tests) | pass: exit 0; installed on RUKUN, no ERROR/Traceback in install or service logs; backup `../odoo-backups/RUKUN_2026-12-21_before_purchase_stock.dump` |
| 2026-12-21 | 20.0.1.0.0 (PKAB item requests: own `pkab.request` model, department head approval via om_approval, purchasing review, funding, RFQ, receipt, confirmation) | pass: `qa_pkab` fresh `-i pkab --test-tags /pkab`: 18 tests, 0 failed, 0 error(s); exit 0 | pass: `-i pkab` on RUKUN, exit 0, no ERROR/Traceback; backup `../odoo-backups/RUKUN_2026-12-21_before_pkab.dump`; `one_step` PO approval set on PT RUKUN Sahabat Senior |
| 2026-12-21 | pkab 20.0.1.0.0 (marketlist numbering per division, receipt closes the marketlist) + pkab_marketlist 20.0.1.0.0 (marketlist flow with stock products, no funding or leader stage, barcode receipt closes) | pass: `qa_pkab_marketlist` fresh `-i pkab_marketlist --test-tags /pkab,/pkab_marketlist`: 27 tests, 0 failed, 0 error(s); exit 0 | pass: `-u pkab -i pkab_marketlist` on RUKUN, exit 0, no ERROR/Traceback; backup `../odoo-backups/RUKUN_2026-12-21_before_pkab_marketlist.dump` |
| 2026-12-21 | pkab 20.0.1.1.0 (site model removed; division is the cost tag; menus: PKAB, Marketlists; admin granted PKAB manager) and pkab_marketlist 20.0.1.0.0 installed on RUKUN | pass: `qa_pkab_marketlist` fresh `-i pkab_marketlist --test-tags /pkab,/pkab_marketlist`: 27 tests, 0 failed, 0 error(s); exit 0 | pass: `-u pkab` then `-i pkab_marketlist` on RUKUN, both exit 0, no ERROR/Traceback; `pkab_site` table and `pkab_request.site_id` dropped by migration `20.0.1.1.0`; backup `../odoo-backups/RUKUN_2026-12-21_before_site_removal.dump` |
| 2026-12-22 | pkab 20.0.1.2.0 (O15: accounting treatment per request line, asset or expense from the product's asset type, accounting manager override; vendor bill line mapped) + pkab_marketlist 20.0.1.1.0 (O16: issue to division as outgoing transfer, division location, COGS and division analytic on the issue) | pass: `qa_pkab_marketlist` fresh `-i pkab_marketlist --test-tags /pkab,/pkab_marketlist`: 36 tests, 0 failed, 0 error(s); exit 0 | pass: `-u pkab,pkab_marketlist` on RUKUN, exit 0, no ERROR/Traceback on RUKUN; backup `../odoo-backups/RUKUN_2026-12-22_before_o15_o16.dump` |
| 2026-12-22 | pkab_marketlist 20.0.1.2.0 (marketlist report wizard: period and division filters, rejected left out, QWeb PDF per marketlist; ML-T05) | pass: `qa_pkab_marketlist` fresh `-i pkab_marketlist --test-tags /pkab,/pkab_marketlist`: 41 tests, 0 failed, 0 error(s); exit 0. PDF rendered in the shell (25 KB) | pass: `-u pkab_marketlist` on RUKUN, exit 0, no ERROR/Traceback on RUKUN; backup `../odoo-backups/RUKUN_2026-12-22_before_ml_report.dump` |
| 2026-12-23 | pkab 20.0.1.3.0 (QA-006: numbers restart every month; legacy number, quantity and receipt fields for the import) | pass: fresh installs `qa_pkab` (`/pkab`): 24 tests, `qa_pkab_marketlist` (`/pkab_marketlist`): 20 tests; 0 failed, 0 error(s); exit 0 | pass: `-u pkab` on RUKUN, exit 0, no ERROR/Traceback; backup `../odoo-backups/RUKUN_2026-12-23_before_pkab_numbering.dump` |
| 2026-12-23 | `tools/import_pkab.py` (IMP-T01, RSS only, dump of 2026-11-26) | pass on a neutralized copy of RUKUN: 3,635 item requests and 2,921 marketlists, stages equal to the dump; 75,443 of 75,460 lines, 17 without quantity kept as text; second run imported nothing; 300 random item requests equal to the dump; no new orders, stock moves, journal entries, mails or active users; commit refused outside `qa_` while the department map is unconfirmed | not run on RUKUN |
| 2026-12-23 | pkab 20.0.1.4.0 + pkab_marketlist 20.0.1.3.0 (QA-007 to QA-009 server-side guards and lock; QA-010 receipts by warehouse users; notices close with their stage, rejection notice; receipt closes after 3 days, PKAB-T10; core reminders off on PKAB orders, C11; asset creation on bill posting tested) | pass, fresh installs: `/pkab` 33 tests, `/pkab_marketlist` 21 tests, `/dana` with both installed 75 tests (DANA-REG); 0 failed, 0 error(s); exit 0 | pass: `-u pkab,pkab_marketlist` on RUKUN, exit 0, no ERROR/Traceback; backup `../odoo-backups/RUKUN_2026-12-23_before_pkab_notices.dump` |
| 2026-12-23 | pkab 20.0.1.4.1 + pkab_marketlist 20.0.1.3.1 (Indonesian labels; new tests for PKAB-T04, PKAB-T12, ML-T03, ML-T04) | pass, fresh installs: `/pkab` 36 tests, `/pkab_marketlist` 23 tests; 0 failed, 0 error(s); exit 0. Indonesian loaded on a throwaway database: menu, form, error and report shown in Indonesian | pass: `-u pkab,pkab_marketlist` on RUKUN, exit 0, no ERROR/Traceback; backup `../odoo-backups/RUKUN_2026-12-23_before_pkab_labels.dump` |
| 2026-12-24 | `tools/create_pkab_users.py` (users and employees for the people of the former application) | pass on a neutralized copy of RUKUN with 17 people: dry run changed nothing; commit created 17 users and 17 employees without passwords or mails; second run created nothing; the RSS import then matched all 17 (5,265 requests) and archived the other 17. With `head_of`: 5 department managers set, a new PKAB request and a new `dana` cash request went to the new head, who could approve them, then to the division head (`dana`); second run changed nothing | not run on RUKUN |
| 2026-12-24 | `tools/create_pkab_users.py` with `existing_login`, `tools/import_pkab.py` matching on e-mail too | pass on a neutralized copy of RUKUN with the real list: 16 users created, 1 existing user kept with its e-mail address set, 5 department managers set; second run changed nothing; the import then matched all 17 and its totals equal the dump; the 6 requests waiting for approval went to the new heads | not run on RUKUN |
| 2026-12-24 | dana 20.0.1.42.0 (QA-011, QA-012) + pkab 20.0.1.5.0 (purchasing closes imported requests without a receipt; QA-012) | pass, fresh installs: `/dana` 77 tests, `/pkab` 39 tests, `/pkab_marketlist` 23 tests; 0 failed, 0 error(s). On a copy of RUKUN: next `dana` number 006 in December, 001 in January and February; 2,032 imported marketlists closed at once in 17 s without stock moves | pass: `-u dana,pkab,pkab_marketlist` on RUKUN, exit 0, no ERROR/Traceback; backup `../odoo-backups/RUKUN_2026-12-24_before_numbering_close.dump` |
| 2026-12-25 | pkab 20.0.1.6.0 + pkab_marketlist 20.0.1.4.0 (QA-013 to QA-019; menus To Approve and Purchasing; marketlist stage bar without the stages it does not have) | pass, fresh installs: `/pkab` 44 tests, `/pkab_marketlist` 26 tests (24 own, 2 of the web client); 0 failed, 0 error(s). In the browser on a throwaway database: marketlist created and submitted by a requester, Purchasing menu and Indonesian labels as a buyer | pass: `-u pkab` on a copy of RUKUN, then on RUKUN, exit 0, no ERROR/Traceback; backup `../odoo-backups/RUKUN_2026-12-25_before_daily_use_fixes.dump` |
| 2026-12-26 | dana 20.0.1.42.0, tests only (QA-A06 and QA-A67 have their tests again; QA-A26, QA-A38 and QA-A48 point to the current tests) | pass: `qa_dana` fresh `-i dana --test-tags /dana`: 79 tests, 0 failed, 0 error(s); exit 0 | not needed: no module code or version change |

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
