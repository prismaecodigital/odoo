import calendar
import re
from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDanaRequest(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company

        cls.advance_account = cls._create_account(
            "DANA1100", "Employee Advance (QA)", "asset_current"
        )
        cls.bank_account = cls._create_account("DANA1110", "Bank (QA)", "asset_cash")
        cls.expense_account = cls._create_account(
            "DANA6100", "Operating Expense (QA)", "expense"
        )
        cls.journal = cls._create_journal()

        # Users
        cls.user_requester = cls._create_user("dana_requester", ["dana.group_dana_user"])
        cls.user_leader = cls._create_user("dana_leader", ["dana.group_dana_leader"])
        cls.user_division_head = cls._create_user(
            "dana_division_head", ["dana.group_dana_leader"]
        )
        cls.user_director = cls._create_user("dana_director", ["dana.group_dana_director"])
        cls.user_finance_manager = cls._create_user(
            "dana_finance_manager", ["dana.group_dana_finance_manager"]
        )
        cls.user_finance_staff = cls._create_user(
            "dana_finance_staff", ["dana.group_dana_finance_staff"]
        )
        cls.user_corp_head = cls._create_user("dana_corp_head", ["dana.group_dana_leader"])
        cls.user_corp_leader = cls._create_user("dana_corp_leader", ["dana.group_dana_leader"])
        cls.user_corp_staff = cls._create_user("dana_corp_staff", ["dana.group_dana_user"])

        cls.company.write(
            {
                "dana_advance_account_id": cls.advance_account.id,
                "dana_expense_account_id": cls.expense_account.id,
                "dana_journal_id": cls.journal.id,
                "dana_director_user_id": cls.user_director.id,
                "dana_finance_manager_user_id": cls.user_finance_manager.id,
                "dana_finance_staff_user_id": cls.user_finance_staff.id,
            }
        )

        # Organisation: Senior Living (division) > QA Department (dept) and a department
        # without a manager; Corporate (division, director required) > Corporate Ops.
        cls.division = cls._create_department("QA Senior Living")
        cls.leader_employee = cls._create_employee("Dana Leader", cls.user_leader)
        cls.department = cls._create_department(
            "Dana QA Department", parent=cls.division, manager=cls.leader_employee
        )
        cls.division_head_employee = cls._create_employee(
            "Dana Division Head", cls.user_division_head, department=cls.division
        )
        cls.division.manager_id = cls.division_head_employee
        cls.leader_employee.department_id = cls.department
        cls.requester_employee = cls._create_employee(
            "Dana Requester", cls.user_requester, department=cls.department
        )
        cls.no_manager_department = cls._create_department(
            "QA Department Without Manager", parent=cls.division
        )
        cls.no_manager_requester = cls._create_user("dana_no_manager", ["dana.group_dana_user"])
        cls._create_employee(
            "No Manager Requester", cls.no_manager_requester, department=cls.no_manager_department
        )

        cls.corporate = cls._create_department("QA Corporate")
        cls.corporate.dana_requires_director = True
        cls.corp_head_employee = cls._create_employee(
            "Corp Head", cls.user_corp_head, department=cls.corporate
        )
        cls.corporate.manager_id = cls.corp_head_employee
        cls.corp_ops = cls._create_department(
            "Corporate Ops", parent=cls.corporate, manager=cls._create_employee(
                "Corp Leader", cls.user_corp_leader, department=cls.corporate
            )
        )
        cls._create_employee("Corp Staff", cls.user_corp_staff, department=cls.corp_ops)

        # Budget: every QA department has a line for the expense account, except dept_no_budget.
        today = fields.Date.context_today(cls.env.user)
        cls.budget = cls.env["account.budget"].create({
            "name": "Dana QA budget",
            "date_from": today.replace(month=1, day=1, year=today.year - 1),
            "date_to": today.replace(month=12, day=31, year=today.year + 1),
            "company_id": cls.company.id,
        })
        cls.position = cls.env["account.budget.position"].create({
            "name": "Dana QA expense",
            "account_ids": [(6, 0, [cls.expense_account.id])],
            "company_id": cls.company.id,
        })
        for dept in (cls.division, cls.department, cls.no_manager_department, cls.corporate, cls.corp_ops):
            cls._create_budget_line(dept, 100000000.0)

        # Dedicated departments for the budget tests.
        cls.dept_small = cls._create_department("QA Small Budget", parent=cls.division)
        cls._create_budget_line(cls.dept_small, 1500000.0)
        cls.dept_no_budget = cls._create_department("QA No Budget", parent=cls.division)
        cls.budget_user = cls._create_user("dana_budget", ["dana.group_dana_user"])
        cls.user_no_budget = cls._create_user("dana_no_budget", ["dana.group_dana_user"])
        cls._create_employee("Budget Requester", cls.budget_user, department=cls.dept_small)
        cls.budget.action_budget_confirm()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @classmethod
    def _create_account(cls, code, name, account_type):
        account = cls.env["account.account"].search([("code", "=", code)], limit=1)
        if not account:
            account = cls.env["account.account"].create(
                {"name": name, "code": code, "account_type": account_type}
            )
        return account

    @classmethod
    def _create_journal(cls):
        journal = cls.env["account.journal"].search(
            [("code", "=", "DANT"), ("company_id", "=", cls.company.id)], limit=1
        )
        if not journal:
            journal = cls.env["account.journal"].create(
                {
                    "name": "Dana Bank (QA)",
                    "code": "DANT",
                    "type": "bank",
                    "company_id": cls.company.id,
                    "default_account_id": cls.bank_account.id,
                }
            )
        return journal

    @classmethod
    def _create_user(cls, login, groups):
        return cls.env["res.users"].create(
            {
                "name": login.replace("_", " ").title(),
                "login": login,
                "email": "%s@example.com" % login,
                "group_ids": [(6, 0, [cls.env.ref(group).id for group in groups])],
            }
        )

    @classmethod
    def _create_department(cls, name, parent=False, manager=False):
        return cls.env["hr.department"].create(
            {
                "name": name,
                "dana_code": re.sub(r"\W", "", name.upper())[:10],
                "company_id": cls.company.id,
                "parent_id": parent.id if parent else False,
                "manager_id": manager.id if manager else False,
            }
        )

    @classmethod
    def _create_employee(cls, name, user, department=False):
        return cls.env["hr.employee"].create(
            {
                "name": name,
                "user_id": user.id,
                "company_id": cls.company.id,
                "department_id": department.id if department else False,
            }
        )

    @classmethod
    def _create_budget_line(cls, department, planned):
        today = fields.Date.context_today(cls.env.user)
        return cls.env["account.budget.line"].create({
            "budget_id": cls.budget.id,
            "analytic_account_id": department.analytic_account_id.id,
            "position_id": cls.position.id,
            "date_from": today.replace(month=1, day=1, year=today.year - 1),
            "date_to": today.replace(month=12, day=31, year=today.year + 1),
            "planned_amount": planned,
        })

    def _create_request(self, amount=1000000.0, user=None):
        user = user or self.user_requester
        return (
            self.env["dana.request"]
            .with_user(user)
            .create(
                {
                    "requester_id": user.id,
                    "purpose": "Field visit",
                    "line_ids": [(0, 0, {
                        "name": "Field visit",
                        "account_id": self.expense_account.id,
                        "amount": amount,
                    })],
                    "company_id": self.company.id,
                    "journal_id": self.journal.id,
                    "advance_account_id": self.advance_account.id,
                }
            )
        )

    def _approve_department_chain(self, request):
        """Approve the department head and division head stages of a Senior Living request."""
        request.with_user(self.user_leader).action_approval_approve()
        request.with_user(self.user_division_head).action_approval_approve()

    def _confirm_transfer(self, request):
        """Finance fills the process date, then processes the request with realization."""
        request.with_user(self.user_finance_staff).write({"processed_date": fields.Date.context_today(self.env.user)})
        request.with_user(self.user_finance_staff).action_confirm_transfer()

    def _to_disbursed(self, amount=1000000.0):
        request = self._create_request(amount)
        request.action_submit()
        self._approve_department_chain(request)
        request.with_user(self.user_finance_manager).action_approval_approve()
        self._confirm_transfer(request)
        return request

    def _attach_receipt(self, request):
        return (
            self.env["ir.attachment"]
            .with_user(self.user_requester)
            .create(
                {
                    "name": "receipt.pdf",
                    "raw": b"%PDF-1.4 fake receipt",
                    "res_model": "dana.request",
                    "res_id": request.id,
                }
            )
        )

    def _submit_realization(self, request, amount_realized):
        attachment = self._attach_receipt(request)
        request.line_ids[:1].real_amount = amount_realized
        request.with_user(self.user_requester).write(
            {
                "realization_note": "Taxi and meals",
                "receipt_attachment_ids": [(6, 0, attachment.ids)],
            }
        )
        request.with_user(self.user_requester).action_submit_realization()

    # ------------------------------------------------------------------
    # Sequence and approval chain
    # ------------------------------------------------------------------

    def test_sequence_and_department(self):
        request = self._create_request()
        self.assertTrue(request.name.startswith(f"{self.division.dana_code}/"))
        self.assertEqual(request.department_id, self.department)
        self.assertEqual(request.division_id, self.division)

    def test_submit_assigns_department_head_activity(self):
        request = self._create_request()
        request.action_submit()
        self.assertEqual(request.status, "waiting_leader")
        self.assertEqual(request.approver_user_ids, self.user_leader)

    def test_department_head_then_division_head(self):
        request = self._create_request()
        request.action_submit()
        request.with_user(self.user_leader).action_approval_approve()
        self.assertEqual(request.status, "waiting_division_head")
        self.assertEqual(request.approver_user_ids, self.user_division_head)
        request.with_user(self.user_division_head).action_approval_approve()
        self.assertEqual(request.status, "waiting_finance_manager")
        self.assertEqual(request.approver_user_ids, self.user_finance_manager)

    def test_director_only_for_flagged_division(self):
        # Senior Living is not flagged: no director step.
        skip = self._create_request()
        skip.action_submit()
        self.assertFalse(skip.director_required)
        self._approve_department_chain(skip)
        self.assertEqual(skip.status, "waiting_finance_manager")

        # Corporate is flagged: the director approves after the division head.
        corp = self._create_request(user=self.user_corp_staff)
        corp.action_submit()
        self.assertTrue(corp.director_required)
        self.assertEqual(corp.approver_leader_id, self.user_corp_leader)
        self.assertEqual(corp.approver_division_head_id, self.user_corp_head)
        corp.with_user(self.user_corp_leader).action_approval_approve()
        self.assertEqual(corp.status, "waiting_division_head")
        corp.with_user(self.user_corp_head).action_approval_approve()
        self.assertEqual(corp.status, "waiting_director")
        self.assertEqual(corp.approver_user_ids, self.user_director)
        corp.with_user(self.user_director).action_approval_approve()
        self.assertEqual(corp.status, "waiting_finance_manager")

    def test_director_step_skipped_when_division_head_is_director(self):
        # John is both Corporate division head and company Director: his approval counts once.
        self.company.dana_director_user_id = self.user_corp_head.id
        try:
            request = self._create_request(user=self.user_corp_staff)
            request.action_submit()
            request.with_user(self.user_corp_leader).action_approval_approve()
            request.with_user(self.user_corp_head).action_approval_approve()
            self.assertEqual(request.status, "waiting_finance_manager")
        finally:
            self.company.dana_director_user_id = self.user_director.id

    def test_department_head_request_skips_own_stage(self):
        request = self._create_request(user=self.user_leader)
        request.action_submit()
        self.assertEqual(request.status, "waiting_division_head")
        self.assertEqual(request.approver_user_ids, self.user_division_head)

    def test_division_head_request_skips_own_stages(self):
        # The division head sits on the division node, so both approval stages are theirs.
        request = self._create_request(user=self.user_division_head)
        request.action_submit()
        self.assertEqual(request.status, "waiting_finance_manager")

    def test_department_without_manager_falls_back_to_division_head(self):
        request = self._create_request(user=self.no_manager_requester)
        self.assertEqual(request.approver_leader_id, self.user_division_head)
        request.action_submit()
        self.assertEqual(request.status, "waiting_leader")
        self.assertEqual(request.approver_user_ids, self.user_division_head)
        request.with_user(self.user_division_head).action_approval_approve()
        self.assertEqual(request.status, "waiting_finance_manager")

    def test_changing_department_manager_updates_approver(self):
        request = self._create_request()
        new_leader = self._create_user("dana_new_leader", ["dana.group_dana_leader"])
        new_employee = self._create_employee("New Leader", new_leader, department=self.department)
        self.department.manager_id = new_employee
        self.assertEqual(request.approver_leader_id, new_leader)

    def test_full_flow_with_refund(self):
        request = self._to_disbursed(1000000.0)
        self.assertEqual(request.status, "waiting_user_realization")
        self.assertEqual(request.activity_ids.user_id, self.user_requester)

        advance = request.sudo().advance_move_id
        self.assertEqual(advance.state, "posted")
        self.assertAlmostEqual(sum(advance.line_ids.mapped("debit")), 1000000.0)
        self.assertAlmostEqual(sum(advance.line_ids.mapped("credit")), 1000000.0)
        advance_line = advance.line_ids.filtered(
            lambda line: line.account_id == self.advance_account
        )
        self.assertAlmostEqual(advance_line.debit, 1000000.0)

        self._submit_realization(request, 800000.0)
        self.assertEqual(request.status, "waiting_leader_realization")
        self.assertAlmostEqual(request.difference, 200000.0)
        self.assertEqual(request.approver_user_ids, self.user_leader)

        request.with_user(self.user_leader).action_approval_approve()
        self.assertEqual(request.status, "waiting_finance_settlement")

        request.with_user(self.user_finance_staff).action_close()
        self.assertEqual(request.status, "done")
        self.assertEqual(request.activity_ids, self.env["mail.activity"])

        settlement = request.sudo().settlement_move_id
        self.assertEqual(settlement.state, "posted")
        self.assertAlmostEqual(sum(settlement.line_ids.mapped("debit")), 1000000.0)
        self.assertAlmostEqual(sum(settlement.line_ids.mapped("credit")), 1000000.0)
        expense_line = settlement.line_ids.filtered(
            lambda line: line.account_id == self.expense_account
        )
        self.assertAlmostEqual(expense_line.debit, 800000.0)
        advance_line = settlement.line_ids.filtered(
            lambda line: line.account_id == self.advance_account
        )
        self.assertAlmostEqual(advance_line.credit, 1000000.0)
        refund_line = settlement.line_ids.filtered(
            lambda line: line.account_id == self.bank_account and line.debit
        )
        self.assertAlmostEqual(refund_line.debit, 200000.0)

    def test_settlement_reimburses_overrun(self):
        request = self._to_disbursed(1000000.0)
        self._submit_realization(request, 1100000.0)
        request.with_user(self.user_leader).action_approval_approve()
        request.with_user(self.user_finance_staff).action_close()
        self.assertEqual(request.status, "done")

        settlement = request.sudo().settlement_move_id
        self.assertEqual(settlement.state, "posted")
        balances = {
            account: sum(settlement.line_ids.filtered(lambda line: line.account_id == account).mapped("balance"))
            for account in settlement.line_ids.account_id
        }
        self.assertEqual(len(balances), 3)
        self.assertAlmostEqual(balances[self.expense_account], 1100000.0)
        self.assertAlmostEqual(balances[self.advance_account], -1000000.0)
        self.assertAlmostEqual(balances[self.bank_account], -100000.0)

    def test_done_request_is_locked(self):
        request = self._to_disbursed(1000000.0)
        self._submit_realization(request, 1000000.0)
        request.with_user(self.user_leader).action_approval_approve()
        request.with_user(self.user_finance_staff).action_close()
        self.assertEqual(request.status, "done")
        with self.assertRaises(UserError):
            request.with_user(self.user_requester).write({"purpose": "changed"})
        with self.assertRaises(UserError):
            request.with_user(self.user_requester).unlink()

    def test_realization_requires_receipt(self):
        request = self._to_disbursed(1000000.0)
        request.line_ids[:1].real_amount = 500000.0
        with self.assertRaises(UserError):
            request.with_user(self.user_requester).action_submit_realization()

    def test_refusal_by_approver_rejects_request(self):
        request = self._create_request()
        request.action_submit()
        self.assertEqual(request.approval_state, "to_approve")
        approval = request.approval_request_id
        self.assertEqual(approval.flow_id, self.env.ref("dana.approval_flow_leader"))
        approval.with_user(self.user_leader).action_refuse("Not in budget")
        self.assertEqual(request.status, "rejected")
        self.assertEqual(request.approval_state, "refused")
        self.assertEqual(request.rejection_reason, "Not in budget")

    def test_reject_by_dana_cancels_open_approval(self):
        request = self._create_request()
        request.action_submit()
        open_request = request.approval_request_id
        request.with_user(self.user_leader).write({"rejection_reason": "Duplicate"})
        request.with_user(self.user_leader).action_reject()
        self.assertEqual(open_request.state, "cancel")
        self.assertEqual(request.status, "rejected")

    def test_budget_blocks_request_over_planned(self):
        first = self._create_request(amount=1000000.0, user=self.budget_user)
        first.action_submit()
        second = self._create_request(amount=1000000.0, user=self.budget_user)
        with self.assertRaises(UserError):
            second.action_submit()

    def test_rejected_request_frees_budget(self):
        first = self._create_request(amount=1000000.0, user=self.budget_user)
        first.action_submit()
        first.rejection_reason = "Not needed"
        first.with_user(self.user_division_head).action_reject()
        second = self._create_request(amount=1000000.0, user=self.budget_user)
        second.action_submit()
        self.assertEqual(second.status, "waiting_leader")

    def test_department_without_budget_is_blocked(self):
        self._create_employee("No Budget Requester", self.user_no_budget, department=self.dept_no_budget)
        request = self._create_request(amount=1000.0, user=self.user_no_budget)
        with self.assertRaises(UserError):
            request.action_submit()

    def test_department_gets_analytic_account(self):
        self.assertTrue(self.dept_small.analytic_account_id)
        self.assertEqual(self.dept_small.analytic_account_id.plan_id.name, "Department")
        self.dept_small.name = "QA Small Budget Renamed"
        self.assertEqual(self.dept_small.analytic_account_id.name, "QA Small Budget Renamed")

    def test_reject_and_reset(self):
        request = self._create_request()
        request.action_submit()
        request.with_user(self.user_leader).write({"rejection_reason": "Budget not available"})
        request.with_user(self.user_leader).action_reject()
        self.assertEqual(request.status, "rejected")
        self.assertEqual(request.activity_ids.user_id, self.user_requester)

        request.with_user(self.user_requester).action_reset_draft()
        self.assertEqual(request.status, "draft")
        self.assertFalse(request.rejection_reason)

    # ------------------------------------------------------------------
    # Authority and department scope
    # ------------------------------------------------------------------

    def test_requester_cannot_approve(self):
        request = self._create_request()
        request.action_submit()
        with self.assertRaises(UserError):
            request.with_user(self.user_requester).action_approval_approve()

    def test_leader_cannot_approve_other_department(self):
        other_leader = self._create_user("dana_other_leader", ["dana.group_dana_leader"])
        other_employee = self._create_employee("Other Leader", other_leader)
        self._create_department("Other Department", manager=other_employee)
        request = self._create_request()
        request.action_submit()
        with self.assertRaises((UserError, AccessError)):
            request.with_user(other_leader).action_approval_approve()

    def test_division_head_cannot_approve_other_division(self):
        request = self._create_request(user=self.user_corp_staff)
        request.action_submit()
        request.with_user(self.user_corp_leader).action_approval_approve()
        with self.assertRaises((UserError, AccessError)):
            request.with_user(self.user_division_head).action_approval_approve()

    def test_department_head_sees_only_own_department(self):
        request = self._create_request()
        other_leader = self._create_user("dana_scope_leader", ["dana.group_dana_leader"])
        self._create_department(
            "Scope Department", manager=self._create_employee("Scope Leader", other_leader)
        )
        requests = self.env["dana.request"].with_user(other_leader).search([("id", "=", request.id)])
        self.assertFalse(requests)
        visible = self.env["dana.request"].with_user(self.user_leader).search([("id", "=", request.id)])
        self.assertEqual(visible, request)

    def test_division_head_sees_division_requests(self):
        request = self._create_request()
        visible = self.env["dana.request"].with_user(self.user_division_head).search([("id", "=", request.id)])
        self.assertEqual(visible, request)
        corp = self._create_request(user=self.user_corp_staff)
        hidden = self.env["dana.request"].with_user(self.user_division_head).search([("id", "=", corp.id)])
        self.assertFalse(hidden)

    # ------------------------------------------------------------------
    # Budget adjustments
    # ------------------------------------------------------------------

    def _add_coa_budget(self, department, code, name, planned):
        """Budget a second expense account for a department, so budget can move to or from it."""
        account = self._create_account(code, name, "expense")
        today = fields.Date.context_today(self.env.user)
        budget = self.env["account.budget"].create({
            "name": "Dana QA %s" % name,
            "date_from": today.replace(month=1, day=1, year=today.year - 1),
            "date_to": today.replace(month=12, day=31, year=today.year + 1),
            "company_id": self.company.id,
        })
        position = self.env["account.budget.position"].create({
            "name": "Dana QA %s" % name,
            "account_ids": [(6, 0, [account.id])],
            "company_id": self.company.id,
        })
        self.env["account.budget.line"].create({
            "budget_id": budget.id,
            "analytic_account_id": department.analytic_account_id.id,
            "position_id": position.id,
            "date_from": today.replace(month=1, day=1, year=today.year - 1),
            "date_to": today.replace(month=12, day=31, year=today.year + 1),
            "planned_amount": planned,
        })
        budget.action_budget_confirm()
        return account

    def _create_adjustment(self, requester, department, source_account, target_account, amount=1000000.0):
        today = fields.Date.context_today(self.env.user)
        return self.env["dana.budget.adjustment"].with_user(requester).create({
            "requester_id": requester.id,
            "department_id": department.id,
            "adjustment_type": "account",
            "source_account_id": source_account.id,
            "source_date_from": today,
            "target_account_id": target_account.id,
            "amount": amount,
            "reason": "Move budget between expense accounts",
        })

    def test_adjustment_chain_division_head_then_director(self):
        travel = self._add_coa_budget(self.department, "DANA6300", "Travel (QA adj)", 1000000.0)
        adjustment = self._create_adjustment(
            self.user_leader, self.department, travel, self.expense_account)
        adjustment.with_user(self.user_leader).action_submit()
        self.assertEqual(adjustment.status, "waiting_division_head")
        self.assertEqual(adjustment.approver_user_ids, self.user_division_head)
        adjustment.with_user(self.user_division_head).action_approval_approve()
        self.assertEqual(adjustment.status, "waiting_director")
        adjustment.with_user(self.user_director).action_approval_approve()
        self.assertEqual(adjustment.status, "approved")

    def test_adjustment_skips_division_head_when_requester(self):
        travel = self._add_coa_budget(self.department, "DANA6301", "Travel (QA skip)", 1000000.0)
        adjustment = self._create_adjustment(
            self.user_division_head, self.department, travel, self.expense_account)
        adjustment.with_user(self.user_division_head).action_submit()
        self.assertEqual(adjustment.status, "waiting_director")

    def test_adjustment_needs_another_account_or_period(self):
        with self.assertRaises(ValidationError):
            self._create_adjustment(
                self.user_leader, self.department, self.expense_account, self.expense_account)

    def test_adjustment_only_uses_budgeted_accounts(self):
        unbudgeted = self._create_account("DANA6302", "Unbudgeted (QA adj)", "expense")
        with self.assertRaises(ValidationError):
            self._create_adjustment(
                self.user_leader, self.department, unbudgeted, self.expense_account)

    def test_adjustment_department_must_be_accessible(self):
        # A department head sees only their own department, not a sibling one.
        travel = self._add_coa_budget(self.dept_small, "DANA6303", "Travel (QA access)", 1000000.0)
        with self.assertRaises(ValidationError):
            self._create_adjustment(
                self.user_leader, self.dept_small, travel, self.expense_account)

    def test_requester_must_be_leader_and_self(self):
        travel = self._add_coa_budget(self.department, "DANA6304", "Travel (QA role)", 1000000.0)
        with self.assertRaises((AccessError, UserError)):
            self._create_adjustment(
                self.user_requester, self.department, travel, self.expense_account)
        with self.assertRaises(UserError):
            self.env["dana.budget.adjustment"].with_user(self.user_leader).create({
                "requester_id": self.user_division_head.id,
                "department_id": self.department.id,
                "source_account_id": travel.id,
                "source_date_from": fields.Date.context_today(self.env.user),
                "source_date_to": fields.Date.context_today(self.env.user),
                "target_account_id": self.expense_account.id,
                "target_date_from": fields.Date.context_today(self.env.user),
                "target_date_to": fields.Date.context_today(self.env.user),
                "amount": 1000.0,
                "reason": "Not my request",
            })

    def test_approved_adjustment_frees_budget(self):
        request = self._create_request(amount=1600000.0, user=self.budget_user)
        with self.assertRaises(UserError):
            request.action_submit()
        travel = self._add_coa_budget(self.dept_small, "DANA6305", "Travel (QA free)", 1000000.0)
        adjustment = self._create_adjustment(
            self.user_division_head, self.dept_small, travel, self.expense_account, amount=1000000.0)
        adjustment.with_user(self.user_division_head).action_submit()
        adjustment.with_user(self.user_director).action_approval_approve()
        self.assertEqual(adjustment.status, "approved")
        request.action_submit()
        self.assertEqual(request.status, "waiting_leader")

    def test_multi_line_totals_and_settlement_per_account(self):
        other_account = self._create_account("DANA6200", "Travel (QA)", "expense")
        today = fields.Date.context_today(self.env.user)
        travel_budget = self.env["account.budget"].create({
            "name": "Dana QA travel budget",
            "date_from": today.replace(month=1, day=1, year=today.year - 1),
            "date_to": today.replace(month=12, day=31, year=today.year + 1),
            "company_id": self.company.id,
        })
        travel_position = self.env["account.budget.position"].create({
            "name": "Dana QA travel",
            "account_ids": [(6, 0, [other_account.id])],
            "company_id": self.company.id,
        })
        self.env["account.budget.line"].create({
            "budget_id": travel_budget.id,
            "analytic_account_id": self.department.analytic_account_id.id,
            "position_id": travel_position.id,
            "date_from": today.replace(month=1, day=1, year=today.year - 1),
            "date_to": today.replace(month=12, day=31, year=today.year + 1),
            "planned_amount": 1000000.0,
        })
        travel_budget.action_budget_confirm()
        request = self._create_request(amount=300000.0)
        self.env["dana.request.line"].create({
            "request_id": request.id,
            "name": "Taxi",
            "account_id": other_account.id,
            "amount": 200000.0,
        })
        self.assertAlmostEqual(request.amount_requested, 500000.0)
        request.action_submit()
        self._approve_department_chain(request)
        request.with_user(self.user_finance_manager).action_approval_approve()
        self._confirm_transfer(request)

        request.line_ids[0].real_amount = 250000.0
        request.line_ids[1].real_amount = 200000.0
        request.receipt_attachment_ids = [(6, 0, self._attach_receipt(request).ids)]
        request.with_user(self.user_requester).action_submit_realization()
        request.with_user(self.user_leader).action_approval_approve()
        request.with_user(self.user_finance_staff).action_close()

        settlement = request.sudo().settlement_move_id
        self.assertAlmostEqual(
            settlement.line_ids.filtered(lambda l: l.account_id == self.expense_account).debit, 250000.0)
        self.assertAlmostEqual(
            settlement.line_ids.filtered(lambda l: l.account_id == other_account).debit, 200000.0)
        self.assertAlmostEqual(sum(settlement.line_ids.mapped("debit")), 500000.0)
        self.assertAlmostEqual(sum(settlement.line_ids.mapped("credit")), 500000.0)

    def test_voucher_numbers_and_status_history(self):
        request = self._create_request()
        self.assertTrue(request.code_voucher.startswith("BKK/"))
        request.code_voucher = "USER-BKK-1"
        request.action_submit()
        self.assertEqual(request.code_voucher, "USER-BKK-1")
        history = self.env["dana.status.history"].search([("request_id", "=", request.id)])
        self.assertIn("waiting_leader", history.mapped("to_status"))
        self.assertIn(("draft", "waiting_leader"), [(h.from_status, h.to_status) for h in history])

    def test_realization_voucher_on_approval(self):
        request = self._to_disbursed(1000000.0)
        self._submit_realization(request, 1000000.0)
        self.assertFalse(request.code_voucher_lrd)
        request.with_user(self.user_leader).action_approval_approve()
        self.assertTrue(request.code_voucher_lrd.startswith("JV/"))

    def test_items_locked_after_submit(self):
        request = self._create_request(amount=1000000.0, user=self.budget_user)
        request.action_submit()
        with self.assertRaises(UserError):
            request.line_ids[:1].with_user(self.budget_user).write({"amount": 5.0})
        with self.assertRaises(UserError):
            self.env["dana.request.line"].with_user(self.budget_user).create({
                "request_id": request.id,
                "name": "Extra",
                "account_id": self.expense_account.id,
                "amount": 1.0,
            })

    def test_realization_over_budget_is_blocked(self):
        request = self._create_request(amount=1000000.0, user=self.budget_user)
        request.action_submit()
        request.with_user(self.user_division_head).action_approval_approve()
        request.with_user(self.user_finance_manager).action_approval_approve()
        self._confirm_transfer(request)
        request.line_ids[:1].real_amount = 1600000.0
        receipt = self.env["ir.attachment"].create({
            "name": "receipt.pdf",
            "raw": b"%PDF-1.4 receipt",
            "res_model": "dana.request",
            "res_id": request.id,
        })
        request.receipt_attachment_ids = [(6, 0, receipt.ids)]
        with self.assertRaises(UserError):
            request.with_user(self.budget_user).action_submit_realization()

    def _create_additional_limit(self, amount):
        return self.env["dana.additional.limit"].with_user(self.user_division_head).create({
            "requester_id": self.user_division_head.id,
            "department_id": self.dept_small.id,
            "expense_account_id": self.expense_account.id,
            "amount": amount,
            "date": fields.Date.context_today(self.env.user),
            "reason": "Extra field trips this month",
        })

    def test_additional_limit_is_director_only(self):
        limit = self._create_additional_limit(500000.0)
        limit.action_submit()
        self.assertEqual(limit.status, "waiting_director")
        self.assertEqual(limit.approver_user_ids, self.user_director)
        limit.with_user(self.user_director).action_approval_approve()
        self.assertEqual(limit.status, "approved")

    def test_approved_additional_limit_raises_budget(self):
        request = self._create_request(amount=1600000.0, user=self.budget_user)
        with self.assertRaises(UserError):
            request.action_submit()
        limit = self._create_additional_limit(1000000.0)
        limit.action_submit()
        limit.with_user(self.user_director).action_approval_approve()
        request.action_submit()
        self.assertEqual(request.status, "waiting_leader")

    def test_realized_request_counts_at_real_amount(self):
        # Budget is 1,500,000 for the department; a 1,400,000 request is realized at 100,000.
        first = self._create_request(amount=1400000.0, user=self.budget_user)
        first.action_submit()
        first.with_user(self.user_division_head).action_approval_approve()
        first.with_user(self.user_finance_manager).action_approval_approve()
        self._confirm_transfer(first)
        first.line_ids[:1].real_amount = 100000.0
        receipt = self.env["ir.attachment"].create({
            "name": "receipt.pdf", "raw": b"%PDF-1.4 receipt",
            "res_model": "dana.request", "res_id": first.id,
        })
        first.receipt_attachment_ids = [(6, 0, receipt.ids)]
        first.with_user(self.budget_user).action_submit_realization()
        # Only 100,000 of the first request is spent, so a 1,000,000 request now fits.
        second = self._create_request(amount=1000000.0, user=self.budget_user)
        second.action_submit()
        self.assertEqual(second.status, "waiting_leader")

    def test_item_shows_planned_and_left_budget(self):
        request = self._create_request(amount=400000.0, user=self.budget_user)
        line = request.line_ids[:1]
        self.assertEqual(line.budget_planned, 1500000.0)
        self.assertEqual(line.budget_available, 1100000.0)
        other = self._create_request(amount=300000.0, user=self.budget_user)
        other.action_submit()
        line.invalidate_recordset(["budget_available"])
        self.assertEqual(line.budget_available, 800000.0)

    def test_processed_date_decides_budget_period(self):
        request = self._create_request(amount=100000.0, user=self.budget_user)
        today = fields.Date.context_today(self.env.user)
        # Request dated far ahead has no budget; the processed date moves it into a budgeted month.
        request.request_date = fields.Date.add(today, days=400)
        with self.assertRaises(UserError):
            request.action_submit()
        request.with_user(self.user_finance_staff).processed_date = today
        self.assertEqual(request.budget_date, today)
        request.action_submit()
        self.assertEqual(request.status, "waiting_leader")

    def test_request_numbered_per_department_and_month(self):
        first = self._create_request(amount=100000.0, user=self.budget_user)
        second = self._create_request(amount=100000.0, user=self.budget_user)
        code = self.division.dana_code
        period = first.request_date.strftime("%y%m")
        self.assertEqual(first.name, f"{code}/{period}/001")
        self.assertEqual(second.name, f"{code}/{period}/002")

    def test_request_number_restarts_every_month(self):
        code = self._create_request().division_id.dana_code
        names = []
        for day in ("2027-01-10", "2027-01-20", "2027-02-05", "2027-01-25"):
            request = self._create_request()
            request.sudo().request_date = day
            request._assign_request_name()
            names.append(request.name)
        self.assertEqual(names, [f"{code}/2701/001", f"{code}/2701/002", f"{code}/2702/001", f"{code}/2701/003"])

    def test_yearly_counter_from_before_continues_without_duplicates(self):
        first = self._create_request()
        division = first.division_id
        sequence = division._dana_request_sequence()
        sequence.date_range_ids.unlink()
        self.env["ir.sequence.date_range"].create({
            "sequence_id": sequence.id, "date_from": "2027-01-01", "date_to": "2027-12-31",
            "number_next_actual": 8})
        first.sudo().name = f"{division.dana_code}/2706/007"
        names = []
        for day in ("2027-03-10", "2027-06-15", "2027-07-01"):
            request = self._create_request()
            request.sudo().request_date = day
            request._assign_request_name()
            names.append(request.name.split("/", 1)[1])
        self.assertEqual(names, ["2703/001", "2706/008", "2707/001"])

    def test_missing_dana_code_blocks_request(self):
        self.division.dana_code = False
        with self.assertRaises(UserError):
            self._create_request(amount=100000.0, user=self.budget_user)

    def test_realized_above_requested_is_allowed_within_budget(self):
        # Budget is per account and period, not per request: spend above the request is allowed.
        request = self._to_disbursed(1000000.0)
        self._submit_realization(request, 1100000.0)
        self.assertEqual(request.status, "waiting_leader_realization")
        self.assertAlmostEqual(request.difference, -100000.0)

    def test_budget_per_coa_blocks_one_coa_even_when_another_has_room(self):
        # Two COAs for the same department: the expense account has 1,500,000, travel has 100,000.
        travel_account = self._create_account("DANA6300", "Travel (QA COA)", "expense")
        today = fields.Date.context_today(self.env.user)
        travel_budget = self.env["account.budget"].create({
            "name": "Dana QA per-COA budget",
            "date_from": today.replace(month=1, day=1, year=today.year - 1),
            "date_to": today.replace(month=12, day=31, year=today.year + 1),
            "company_id": self.company.id,
        })
        travel_position = self.env["account.budget.position"].create({
            "name": "Dana QA travel COA",
            "account_ids": [(6, 0, [travel_account.id])],
            "company_id": self.company.id,
        })
        self.env["account.budget.line"].create({
            "budget_id": travel_budget.id,
            "analytic_account_id": self.dept_small.analytic_account_id.id,
            "position_id": travel_position.id,
            "date_from": today.replace(month=1, day=1, year=today.year - 1),
            "date_to": today.replace(month=12, day=31, year=today.year + 1),
            "planned_amount": 100000.0,
        })
        travel_budget.action_budget_confirm()
        # First request: 1,400,000 on the expense COA and 50,000 on travel. Both fit.
        first = self._create_request(amount=1400000.0, user=self.budget_user)
        first.line_ids = [(0, 0, {"name": "Travel", "account_id": travel_account.id, "amount": 50000.0})]
        first.action_submit()
        self.assertEqual(first.status, "waiting_leader")
        # Second request: 200,000 on the expense COA has only 100,000 left there, though travel has room.
        second = self._create_request(amount=200000.0, user=self.budget_user)
        with self.assertRaises(UserError):
            second.action_submit()

    def test_requester_cannot_create_or_change_for_another_user(self):
        other = self.user_corp_staff
        with self.assertRaises(UserError):
            self.env["dana.request"].with_user(self.budget_user).create({
                "requester_id": other.id,
                "line_ids": [(0, 0, {"name": "x", "account_id": self.expense_account.id, "amount": 1000.0})],
                "company_id": self.company.id,
                "journal_id": self.journal.id,
                "advance_account_id": self.advance_account.id,
            })
        request = self._create_request(amount=1000.0, user=self.budget_user)
        with self.assertRaises(UserError):
            request.with_user(self.budget_user).write({"requester_id": other.id})

    def test_request_date_cannot_be_before_today(self):
        request = self._create_request(amount=1000.0, user=self.budget_user)
        today = fields.Date.context_today(self.env.user)
        request.request_date = today
        request.request_date = fields.Date.add(today, days=3)
        with self.assertRaises(ValidationError):
            request.request_date = fields.Date.add(today, days=-1)

    def test_only_finance_sets_processed_date(self):
        request = self._create_request(amount=1000.0, user=self.budget_user)
        today = fields.Date.context_today(self.env.user)
        with self.assertRaises(UserError):
            request.with_user(self.budget_user).write({"processed_date": today})
        request.with_user(self.user_finance_staff).write({"processed_date": today})
        self.assertEqual(request.processed_date, today)

    def test_item_coas_follow_department_budget(self):
        # The department budget covers the expense account only, so travel is not offered.
        travel_account = self._create_account("DANA6400", "Travel (QA access)", "expense")
        request = self._create_request(amount=1000.0, user=self.budget_user)
        line = request.line_ids[:1]
        self.assertIn(self.expense_account, line.allowed_account_ids)
        self.assertNotIn(travel_account, line.allowed_account_ids)
        # A department with no budget offers no COA at all.
        request.department_id = self.dept_no_budget
        request.invalidate_recordset(["department_id"])
        line.invalidate_recordset(["allowed_account_ids"])
        self.assertFalse(line.allowed_account_ids)

    def test_requester_can_create_and_submit_without_journal_access(self):
        request = self.env["dana.request"].with_user(self.budget_user).create({
            "requester_id": self.budget_user.id,
            "purpose": "Field visit",
            "line_ids": [(0, 0, {
                "name": "Field visit",
                "account_id": self.expense_account.id,
                "amount": 100000.0,
            })],
        })
        self.assertTrue(request.journal_id)
        request.with_user(self.budget_user).action_submit()
        self.assertEqual(request.status, "waiting_leader")

    def test_form_has_no_reject_button_and_no_links_on_people(self):
        arch = self.env.ref("dana.view_dana_request_form").arch
        self.assertNotIn('name="action_reject"', arch)
        self.assertIn('name="action_approval_open_refuse"', arch)
        self.assertIn("no_open", arch)

    def _ready_to_process(self, amount=1000000.0):
        request = self._create_request(amount)
        request.action_submit()
        self._approve_department_chain(request)
        request.with_user(self.user_finance_manager).action_approval_approve()
        self.assertEqual(request.status, "waiting_finance_process")
        return request

    def test_process_needs_processed_date(self):
        request = self._ready_to_process()
        with self.assertRaises(UserError):
            request.with_user(self.user_finance_staff).action_open_process_wizard()

    def test_process_without_realization_marks_done(self):
        request = self._ready_to_process(1000000.0)
        request.with_user(self.user_finance_staff).write({"processed_date": fields.Date.context_today(self.env.user)})
        wizard = self.env["dana.process.wizard"].with_user(self.user_finance_staff).create({
            "request_id": request.id,
            "needs_realization": False,
        })
        wizard.action_confirm()
        self.assertEqual(request.status, "done")
        move = request.sudo().advance_move_id
        self.assertEqual(move.state, "posted")
        self.assertAlmostEqual(sum(move.line_ids.mapped("debit")), 1000000.0)
        self.assertAlmostEqual(sum(move.line_ids.mapped("credit")), 1000000.0)
        self.assertEqual(request.realization_date, request.processed_date)
        self.assertAlmostEqual(request.amount_realized, 1000000.0)

    def test_process_with_realization_opens_realization(self):
        request = self._ready_to_process(1000000.0)
        request.with_user(self.user_finance_staff).write({"processed_date": fields.Date.context_today(self.env.user)})
        wizard = self.env["dana.process.wizard"].with_user(self.user_finance_staff).create({
            "request_id": request.id,
            "needs_realization": True,
        })
        wizard.action_confirm()
        self.assertEqual(request.status, "waiting_user_realization")

    def test_submit_realization_button_hidden_from_finance(self):
        arch = self.env.ref("dana.view_dana_request_form").arch
        button = arch[arch.index('name="action_submit_realization"') - 120:arch.index('name="action_submit_realization"') + 240]
        self.assertIn("can_submit_realization", button)

    def test_processed_date_is_the_only_process_date(self):
        self.assertNotIn("finance_process_date", self.env["dana.request"]._fields)

    def test_only_requester_or_leader_can_submit_realization(self):
        request = self._to_disbursed(100000.0)
        with self.assertRaises(UserError):
            request.with_user(self.user_finance_manager).action_submit_realization()

    def test_form_has_no_cancel_button(self):
        arch = self.env.ref("dana.view_dana_request_form").arch
        self.assertNotIn('name="action_cancel"', arch)
        self.assertFalse(hasattr(self.env["dana.request"], "action_cancel"))

    def test_request_list_opens_on_active_filter(self):
        action = self.env.ref("dana.action_dana_request")
        self.assertEqual(action.context and eval(action.context).get("search_default_filter_active"), 1)
        domain = self.env.ref("dana.view_dana_request_search").arch
        self.assertIn('name="filter_active"', domain)

    def test_department_choice_limited_to_own_departments(self):
        accessible = self.env["hr.department"].with_user(self.user_leader)._dana_accessible_departments()
        self.assertIn(self.department, accessible)
        self.assertNotIn(self.corporate, accessible)
        self.assertNotIn(self.dept_small, accessible)
        director_view = self.env["hr.department"].with_user(self.user_director)._dana_accessible_departments()
        self.assertIn(self.dept_small, director_view)

    def test_finance_views_adjustments_and_limits_but_cannot_create(self):
        for model in ("dana.budget.adjustment", "dana.additional.limit"):
            for user in (self.user_finance_manager, self.user_finance_staff):
                self.assertTrue(self.env[model].with_user(user).has_access("read"))
                self.assertFalse(self.env[model].with_user(user).has_access("create"))

    def test_plain_user_cannot_see_adjustments_or_limits(self):
        for model in ("dana.budget.adjustment", "dana.additional.limit"):
            self.assertFalse(self.env[model].with_user(self.user_requester).has_access("read"))

    def test_difference_shows_while_requester_realizes(self):
        # RSL/2612/004: 150,000 requested, 200,000 spent: the employee is owed 50,000.
        request = self._to_disbursed(150000.0)
        self.assertEqual(request.status, "waiting_user_realization")
        request.line_ids[:1].real_amount = 200000.0
        self.assertAlmostEqual(request.difference, -50000.0)

    def test_requester_can_edit_realized_amount_in_form(self):
        arch = self.env.ref("dana.view_dana_request_form").arch
        self.assertIn("status not in ('draft', 'waiting_user_realization')", arch)
        request = self._to_disbursed(150000.0)
        line = request.line_ids[:1]
        line.with_user(self.user_requester).real_amount = 200000.0
        self.assertAlmostEqual(request.difference, -50000.0)

    def test_refused_realization_goes_back_to_requester(self):
        request = self._to_disbursed(150000.0)
        self._submit_realization(request, 170000.0)
        self.assertEqual(request.status, "waiting_leader_realization")
        request._approval_pending_request().with_user(request.realization_approver_id).action_refuse("Missing receipt")
        self.assertEqual(request.status, "waiting_user_realization")
        self.assertEqual(request.line_ids[:1].real_amount, 170000.0)

    def test_realization_items_can_be_changed_added_and_removed(self):
        request = self._to_disbursed(150000.0)
        line = request.line_ids[:1]
        line.with_user(self.user_requester).name = "Phone top-up (corrected)"
        extra = self.env["dana.request.line"].with_user(self.user_requester).create({
            "request_id": request.id,
            "name": "Taxi",
            "account_id": self.expense_account.id,
            "real_amount": 50000.0,
        })
        self.assertEqual(extra.amount, 0.0)
        extra.with_user(self.user_requester).unlink()
        self.assertEqual(len(request.line_ids), 1)
        with self.assertRaises(UserError):
            line.with_user(self.user_requester).amount = 1.0
        with self.assertRaises(UserError):
            request.line_ids.with_user(self.user_requester).unlink()

    def test_zero_realization_can_be_submitted_without_receipt(self):
        request = self._to_disbursed(150000.0)
        request.line_ids[:1].real_amount = 0.0
        request.with_user(self.user_requester).action_submit_realization()
        self.assertEqual(request.status, "waiting_leader_realization")

    def test_department_head_can_process_realization_items_on_behalf(self):
        request = self._to_disbursed(150000.0)
        line = request.line_ids[:1]
        line.with_user(self.user_leader).name = "Phone top-up (by head)"
        self.env["dana.request.line"].with_user(self.user_leader).create({
            "request_id": request.id,
            "name": "Taxi (by head)",
            "account_id": self.expense_account.id,
            "real_amount": 50000.0,
        })
        self.assertEqual(len(request.line_ids), 2)
        with self.assertRaises(AccessError):
            self.env["dana.request.line"].with_user(self.user_corp_leader).create({
                "request_id": request.id,
                "name": "Not my request",
                "account_id": self.expense_account.id,
                "real_amount": 1.0,
            })

    def test_money_in_messages_uses_currency_format(self):
        request = self._create_request(amount=1000.0)
        formatted = request._format_money(1002000000.0)
        self.assertIn("1.002.000.000", formatted)
        self.assertTrue(formatted.startswith(request.currency_id.symbol))

    def test_every_over_budget_account_is_listed(self):
        travel = self._add_coa_budget(self.dept_small, "DANA6306", "Travel (QA multi)", 100000.0)
        request = self._create_request(amount=1600000.0, user=self.budget_user)
        self.env["dana.request.line"].create({
            "request_id": request.id,
            "name": "Taxi",
            "account_id": travel.id,
            "amount": 300000.0,
        })
        with self.assertRaises(UserError) as cm:
            request.action_submit()
        message = str(cm.exception)
        self.assertIn("You are over budget. Please check this:", message)
        self.assertIn("* %s:" % self.expense_account.name, message)
        self.assertIn("* %s:" % travel.name, message)

    def test_period_adjustment_moves_between_periods_of_one_account(self):
        today = fields.Date.context_today(self.env.user)
        adjustment = self.env["dana.budget.adjustment"].with_user(self.user_leader).create({
            "requester_id": self.user_leader.id,
            "department_id": self.department.id,
            "adjustment_type": "period",
            "source_account_id": self.expense_account.id,
            "source_date_from": today.replace(month=1, day=1, year=today.year - 1),
            "source_date_to": today.replace(month=12, day=31, year=today.year - 1),
            "target_date_from": today.replace(month=1, day=1, year=today.year),
            "target_date_to": today.replace(month=12, day=31, year=today.year),
            "amount": 500000.0,
            "reason": "Move to next year",
        })
        self.assertEqual(adjustment.target_account_id, self.expense_account)

    def test_adjustment_routes_cannot_be_mixed(self):
        travel = self._add_coa_budget(self.department, "DANA6308", "Travel (QA mix)", 1000000.0)
        this_month = fields.Date.context_today(self.env.user).replace(day=1)
        next_month = fields.Date.add(this_month, months=1)
        # Period to period, but towards another account.
        with self.assertRaisesRegex(ValidationError, "stays on one account"):
            self.env["dana.budget.adjustment"].with_user(self.user_leader).create({
                "requester_id": self.user_leader.id,
                "department_id": self.department.id,
                "adjustment_type": "period",
                "source_account_id": travel.id,
                "source_date_from": this_month,
                "target_account_id": self.expense_account.id,
                "target_date_from": next_month,
                "amount": 1000.0,
                "reason": "Both at once",
            })
        # Account to account, but towards another period.
        adjustment = self._create_adjustment(
            self.user_leader, self.department, travel, self.expense_account, amount=1000.0)
        with self.assertRaisesRegex(ValidationError, "stays in one period"):
            adjustment.write({"target_date_to": fields.Date.add(next_month, months=1, days=-1)})

    def test_account_move_shares_one_period(self):
        travel = self._add_coa_budget(self.department, "DANA6307", "Travel (QA route)", 1000000.0)
        today = fields.Date.context_today(self.env.user)
        adjustment = self.env["dana.budget.adjustment"].with_user(self.user_leader).create({
            "requester_id": self.user_leader.id,
            "department_id": self.department.id,
            "adjustment_type": "account",
            "source_account_id": travel.id,
            "source_date_from": today.replace(day=1),
            "target_account_id": self.expense_account.id,
            "target_date_from": today.replace(month=1, day=1, year=today.year),
            "target_date_to": today.replace(month=12, day=31, year=today.year),
            "amount": 1000.0,
            "reason": "Same period only",
        })
        self.assertEqual(adjustment.target_date_from, adjustment.source_date_from)
        self.assertEqual(adjustment.target_date_to, adjustment.source_date_to)
        self.assertEqual(adjustment.source_date_from.day, 1)
        self.assertEqual(adjustment.source_date_to.day, calendar.monthrange(today.year, today.month)[1])

    def test_additional_limit_is_stored_on_first_of_month(self):
        limit = self.env["dana.additional.limit"].with_user(self.user_division_head).create({
            "requester_id": self.user_division_head.id,
            "department_id": self.dept_small.id,
            "expense_account_id": self.expense_account.id,
            "amount": 100000.0,
            "date": fields.Date.context_today(self.env.user).replace(day=17),
            "reason": "Month picker",
        })
        self.assertEqual(limit.date.day, 1)
