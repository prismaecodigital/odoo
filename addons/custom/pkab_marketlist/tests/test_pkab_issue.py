from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestPkabIssue(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.po_double_validation = "one_step"
        Account = cls.env["account.account"]
        cls.stock_account = Account.create({"name": "QA Stock", "code": "QAI1300", "account_type": "asset_current"})
        cls.cogs_account = Account.create({"name": "QA COGS", "code": "QAI5000", "account_type": "expense_direct_cost"})
        cls.journal = cls.env["account.journal"].create({
            "name": "QA Stock Journal", "code": "QAISJ", "type": "general", "company_id": cls.company.id})
        cls.category = cls.env["product.category"].create({
            "name": "QA Marketlist Goods",
            "property_cost_method": "average",
            "property_valuation": "real_time",
            "property_stock_valuation_account_id": cls.stock_account.id,
            "property_stock_journal": cls.journal.id,
            "property_account_expense_categ_id": cls.cogs_account.id,
        })
        cls.uom_unit = cls.env.ref("uom.product_uom_unit")
        cls.rice = cls.env["product.product"].create({
            "name": "QA Rice", "type": "consu", "is_storable": True, "categ_id": cls.category.id,
            "uom_id": cls.uom_unit.id, "purchase_ok": True, "standard_price": 10.0})
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.purchaser = Users.create({"name": "Issue Purchaser", "login": "issue_purchaser",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_purchasing").id])]})
        cls.requester = Users.create({"name": "Issue Requester", "login": "issue_requester",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_user").id])]})
        cls.division = cls.env["hr.department"].create({
            "name": "Issue Division", "pkab_code": "ISD", "company_id": cls.company.id})
        cls.vendor = cls.env["res.partner"].create({"name": "Issue Vendor"})

    def _done_marketlist(self, qty=3, receive_as=None):
        request = self.env["pkab.request"].with_user(self.requester).create({
            "request_type": "marketlist", "requester_id": self.requester.id,
            "department_id": self.division.id,
            "line_ids": [(0, 0, {"name": "QA Rice", "product_id": self.rice.id,
                                 "product_qty": qty, "uom_id": self.uom_unit.id, "unit_price": 10.0})],
        })
        request.with_user(self.requester).action_submit()
        request.with_user(self.purchaser).partner_id = self.vendor
        request.with_user(self.purchaser).action_to_buying()
        request.with_user(self.purchaser).action_create_rfq()
        order = request.sudo().purchase_order_ids
        self.env.invalidate_all()
        for picking in order.picking_ids.with_user(receive_as or self.env.user):
            for move in picking.move_ids:
                move.quantity = move.product_uom_qty
            picking.button_validate()
        self.assertEqual(request.stage, "done")
        return request

    def _issue(self, request, qty):
        request.with_user(self.purchaser).action_issue_to_division()
        picking = request.sudo().line_ids.issue_move_ids.picking_id[-1:]
        for move in picking.move_ids:
            move.quantity = qty
        picking.with_context(skip_backorder=True).button_validate()
        return picking

    def test_issue_moves_stock_to_division_location(self):
        request = self._done_marketlist(qty=3)
        picking = self._issue(request, 2)
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.location_dest_id.pkab_division_id, self.division)
        line = request.sudo().line_ids
        self.assertEqual(line.issued_qty, 2)
        self.assertEqual(line.to_issue_qty, 1)

    def test_receipt_by_a_warehouse_user_closes_the_marketlist(self):
        keeper = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Store Keeper", "login": "issue_keeper",
            "group_ids": [(6, 0, [self.env.ref("stock.group_stock_user").id])]})
        request = self._done_marketlist(receive_as=keeper)
        self.assertEqual(request.stage, "done")

    def test_cannot_issue_more_than_received(self):
        request = self._done_marketlist(qty=3)
        self._issue(request, 3)
        with self.assertRaises(UserError):
            request.with_user(self.purchaser).action_issue_to_division()

    def test_issue_costs_the_division_analytic_account(self):
        request = self._done_marketlist(qty=3)
        picking = self._issue(request, 2)
        move = picking.move_ids
        division_account = self.division.analytic_account_id
        self.assertTrue(move.analytic_account_line_ids, "no analytic line on the issue")
        column = division_account.plan_id._column_name()
        self.assertEqual(move.analytic_account_line_ids[column], division_account)
        self.assertAlmostEqual(sum(move.analytic_account_line_ids.mapped("amount")), -20.0, places=2)

    def test_issue_books_cogs(self):
        request = self._done_marketlist(qty=3)
        picking = self._issue(request, 2)
        account_move = picking.move_ids.account_move_id
        self.assertTrue(account_move, "no journal entry for the issue")
        self.assertIn(self.cogs_account, account_move.line_ids.account_id)
