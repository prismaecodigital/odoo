from odoo.exceptions import UserError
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
        cls.company.write(
            {
                "dana_require_director": False,
                "dana_advance_account_id": cls.advance_account.id,
                "dana_expense_account_id": cls.expense_account.id,
                "dana_journal_id": cls.journal.id,
            }
        )

        cls.user_requester = cls._create_user("dana_requester", ["dana.group_dana_user"])
        cls.user_leader = cls._create_user("dana_leader", ["dana.group_dana_leader"])
        cls.user_director = cls._create_user("dana_director", ["dana.group_dana_director"])
        cls.user_finance_manager = cls._create_user(
            "dana_finance_manager", ["dana.group_dana_finance_manager"]
        )
        cls.user_finance_staff = cls._create_user(
            "dana_finance_staff", ["dana.group_dana_finance_staff"]
        )

        cls.leader_employee = cls.env["hr.employee"].create(
            {
                "name": "Dana Leader",
                "user_id": cls.user_leader.id,
                "company_id": cls.company.id,
            }
        )
        cls.requester_employee = cls.env["hr.employee"].create(
            {
                "name": "Dana Requester",
                "user_id": cls.user_requester.id,
                "parent_id": cls.leader_employee.id,
                "company_id": cls.company.id,
            }
        )
        cls.department = cls.env["hr.department"].create(
            {
                "name": "Dana QA Department",
                "company_id": cls.company.id,
                "manager_id": cls.leader_employee.id,
            }
        )
        cls.requester_employee.write({"department_id": cls.department.id})

    @classmethod
    def _create_account(cls, code, name, account_type):
        account = cls.env["account.account"].search([("code", "=", code)], limit=1)
        if not account:
            account = cls.env["account.account"].create(
                {
                    "name": name,
                    "code": code,
                    "account_type": account_type,
                }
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

    def _create_request(self, amount=1000000.0, user=None):
        return (
            self.env["dana.request"]
            .with_user(user or self.user_requester)
            .create(
                {
                    "requester_id": (user or self.user_requester).id,
                    "purpose": "Field visit",
                    "amount_requested": amount,
                    "company_id": self.company.id,
                    "journal_id": self.journal.id,
                    "advance_account_id": self.advance_account.id,
                    "expense_account_id": self.expense_account.id,
                }
            )
        )

    def _to_disbursed(self, amount=1000000.0):
        request = self._create_request(amount)
        request.action_submit()
        request.with_user(self.user_leader).action_approve_leader()
        request.with_user(self.user_finance_manager).action_approve_finance_manager()
        request.with_user(self.user_finance_staff).action_confirm_transfer()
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
        request.with_user(self.user_requester).write(
            {
                "amount_realized": amount_realized,
                "realization_note": "Taxi and meals",
                "receipt_attachment_ids": [(6, 0, attachment.ids)],
            }
        )
        request.with_user(self.user_requester).action_submit_realization()

    # ------------------------------------------------------------------
    # Tests
    # ------------------------------------------------------------------

    def test_sequence_and_department(self):
        request = self._create_request()
        self.assertTrue(request.name.startswith("DANA/"))
        self.assertEqual(request.department_id, self.department)

    def test_submit_assigns_leader_activity(self):
        request = self._create_request()
        request.action_submit()
        self.assertEqual(request.status, "waiting_leader")
        self.assertEqual(request.activity_ids.user_id, self.user_leader)

    def test_director_step_toggle(self):
        # Toggle off: the director step is skipped.
        self.assertFalse(self.company.dana_require_director)
        skip = self._create_request(1000000.0)
        skip.action_submit()
        self.assertFalse(skip.director_required)
        skip.with_user(self.user_leader).action_approve_leader()
        self.assertEqual(skip.status, "waiting_finance_manager")
        self.assertEqual(skip.activity_ids.user_id, self.user_finance_manager)

        # Toggle on: every request waits for director approval, whatever the amount.
        self.company.dana_require_director = True
        required = self._create_request(1000.0)
        required.action_submit()
        self.assertTrue(required.director_required)
        required.with_user(self.user_leader).action_approve_leader()
        self.assertEqual(required.status, "waiting_director")
        self.assertEqual(required.activity_ids.user_id, self.user_director)
        required.with_user(self.user_director).action_approve_director()
        self.assertEqual(required.status, "waiting_finance_manager")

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
        self.assertEqual(request.activity_ids.user_id, self.user_leader)

        request.with_user(self.user_leader).action_approve_realization()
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
        self._submit_realization(request, 1200000.0)
        self.assertAlmostEqual(request.difference, -200000.0)
        request.with_user(self.user_leader).action_approve_realization()
        request.with_user(self.user_finance_staff).action_close()

        settlement = request.sudo().settlement_move_id
        self.assertEqual(settlement.state, "posted")
        expense_line = settlement.line_ids.filtered(
            lambda line: line.account_id == self.expense_account
        )
        self.assertAlmostEqual(expense_line.debit, 1200000.0)
        reimbursement = settlement.line_ids.filtered(
            lambda line: line.account_id == self.bank_account and line.credit
        )
        self.assertAlmostEqual(reimbursement.credit, 200000.0)
        self.assertAlmostEqual(
            sum(settlement.line_ids.mapped("debit")),
            sum(settlement.line_ids.mapped("credit")),
        )

    def test_done_request_is_locked(self):
        request = self._to_disbursed(1000000.0)
        self._submit_realization(request, 1000000.0)
        request.with_user(self.user_leader).action_approve_realization()
        request.with_user(self.user_finance_staff).action_close()
        self.assertEqual(request.status, "done")
        with self.assertRaises(UserError):
            request.with_user(self.user_requester).write({"purpose": "changed"})
        with self.assertRaises(UserError):
            request.with_user(self.user_requester).unlink()

    def test_realization_requires_receipt(self):
        request = self._to_disbursed(1000000.0)
        request.with_user(self.user_requester).write({"amount_realized": 500000.0})
        with self.assertRaises(UserError):
            request.with_user(self.user_requester).action_submit_realization()

    def test_reject_and_reset(self):
        request = self._create_request()
        request.action_submit()
        request.with_user(self.user_leader).write(
            {"rejection_reason": "Budget not available"}
        )
        request.with_user(self.user_leader).action_reject()
        self.assertEqual(request.status, "rejected")
        self.assertEqual(request.activity_ids.user_id, self.user_requester)

        request.with_user(self.user_requester).action_reset_draft()
        self.assertEqual(request.status, "draft")
        self.assertFalse(request.rejection_reason)

    def test_requester_cannot_approve(self):
        request = self._create_request()
        request.action_submit()
        with self.assertRaises(UserError):
            request.with_user(self.user_requester).action_approve_leader()

    def test_leader_cannot_approve_other_department(self):
        other_leader = self._create_user("dana_other_leader", ["dana.group_dana_leader"])
        other_employee = self.env["hr.employee"].create(
            {
                "name": "Other Leader",
                "user_id": other_leader.id,
                "company_id": self.company.id,
            }
        )
        other_department = self.env["hr.department"].create(
            {
                "name": "Other Department",
                "company_id": self.company.id,
                "manager_id": other_employee.id,
            }
        )
        other_employee.write({"department_id": other_department.id})

        request = self._create_request()
        request.action_submit()
        with self.assertRaises(UserError):
            request.with_user(other_leader).action_approve_leader()
