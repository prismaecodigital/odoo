from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestPkabAccounting(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.po_double_validation = "one_step"
        Account = cls.env["account.account"]
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.asset_account = Account.create({"name": "QA Fixed Asset", "code": "QAT1500",
                                            "account_type": "asset_fixed"})
        cls.depr_account = Account.create({"name": "QA Accumulated Depreciation", "code": "QAT1590",
                                           "account_type": "asset_fixed"})
        cls.depr_expense = Account.create({"name": "QA Depreciation Expense", "code": "QAT6500",
                                           "account_type": "expense_depreciation"})
        cls.expense_account = Account.create({"name": "QA Office Expense", "code": "QAT6100",
                                              "account_type": "expense"})
        cls.journal = cls.env["account.journal"].create({
            "name": "QA Misc", "code": "QATMS", "type": "general", "company_id": cls.company.id})
        cls.category = cls.env["account.asset.category"].create({
            "name": "QA Equipment", "type": "purchase",
            "account_asset_id": cls.asset_account.id,
            "account_depreciation_id": cls.depr_account.id,
            "account_depreciation_expense_id": cls.depr_expense.id,
            "journal_id": cls.journal.id,
            "method_number": 36, "method_period": 1,
        })
        cls.category_qa = cls.env["product.category"].create({
            "name": "QA Office Supplies", "property_account_expense_categ_id": cls.expense_account.id})
        cls.uom_unit = cls.env.ref("uom.product_uom_unit")
        cls.laptop = cls.env["product.product"].create({
            "name": "QA Laptop", "type": "consu", "is_storable": False,
            "uom_id": cls.uom_unit.id, "purchase_ok": True, "asset_category_id": cls.category.id,
            "categ_id": cls.category_qa.id})
        cls.paper = cls.env["product.product"].create({
            "name": "QA Paper", "type": "consu", "is_storable": False,
            "uom_id": cls.uom_unit.id, "purchase_ok": True, "categ_id": cls.category_qa.id})
        cls.manager = Users.create({"name": "Acc Manager", "login": "acc_manager",
                                    "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_manager").id,
                                                          cls.env.ref("account.group_account_manager").id])]})
        cls.requester = Users.create({"name": "Acc Requester", "login": "acc_requester",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_user").id])]})
        cls.purchaser = Users.create({"name": "Acc Purchaser", "login": "acc_purchaser",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_purchasing").id])]})
        cls.leader = Users.create({"name": "Acc Head", "login": "acc_head",
                                   "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_leader").id])]})
        cls.division = cls.env["hr.department"].create({
            "name": "Acc Division", "pkab_code": "ACD", "company_id": cls.company.id,
            "manager_id": cls.env["hr.employee"].create({"name": "Acc Head Emp", "user_id": cls.leader.id,
                                                         "company_id": cls.company.id}).id})
        cls.vendor = cls.env["res.partner"].create({"name": "Acc Vendor"})

    def _bill_for(self, product, treatment=None):
        """Submit an item request for product, buy it, and return the vendor bill line of the RFQ."""
        request = self.env["pkab.request"].with_user(self.leader).create({
            "requester_id": self.leader.id, "department_id": self.division.id,
            "line_ids": [(0, 0, {"name": product.name, "product_id": product.id,
                                 "product_qty": 1, "uom_id": self.uom_unit.id, "unit_price": 100.0})],
        })
        if treatment:
            request.line_ids.with_user(self.manager).accounting_treatment = treatment
        request.with_user(self.leader).action_submit()
        request.with_user(self.purchaser).partner_id = self.vendor
        request.with_user(self.purchaser).action_to_funding()
        request.with_user(self.purchaser).action_to_buying()
        request.with_user(self.purchaser).action_create_rfq()
        order = request.sudo().purchase_order_ids
        order.sudo().action_create_invoice()
        bill = order.sudo().invoice_ids
        return bill.invoice_line_ids.filtered(lambda line: line.display_type == "product")

    def test_product_setting_books_asset_from_asset_type(self):
        line = self._bill_for(self.laptop)
        self.assertEqual(line.asset_category_id, self.category)
        self.assertEqual(line.account_id, self.asset_account)

    def test_product_setting_books_expense_without_asset_type(self):
        line = self._bill_for(self.paper)
        self.assertFalse(line.asset_category_id)
        self.assertEqual(line.account_id, self.expense_account)

    def test_manager_can_force_expense_on_asset_type(self):
        line = self._bill_for(self.laptop, treatment="expense")
        self.assertFalse(line.asset_category_id)
        self.assertEqual(line.account_id, self.expense_account)

    def test_asset_treatment_needs_asset_type(self):
        with self.assertRaises(UserError):
            self._bill_for(self.paper, treatment="asset")

    def test_only_accounting_manager_changes_treatment(self):
        request = self.env["pkab.request"].with_user(self.requester).create({
            "department_id": self.division.id,
            "line_ids": [(0, 0, {"name": "Paper", "product_qty": 1, "uom_id": self.uom_unit.id})],
        })
        with self.assertRaises(UserError):
            request.with_user(self.requester).line_ids.accounting_treatment = "asset"

    def test_posting_the_bill_creates_the_asset(self):
        self.vendor.property_account_payable_id = self.env["account.account"].create({
            "name": "QA Payable", "code": "QAT2100", "account_type": "liability_payable", "reconcile": True})
        line = self._bill_for(self.laptop)
        line.quantity = 1  # nothing was received in this test, so the bill proposes 0
        line.move_id.invoice_date = fields.Date.today()
        line.move_id.action_post()
        asset = self.env["account.asset.asset"].search([("category_id", "=", self.category.id)])
        self.assertEqual(len(asset), 1)
        self.assertEqual(asset.value, 100.0)
