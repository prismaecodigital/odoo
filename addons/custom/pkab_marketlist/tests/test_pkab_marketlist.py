from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestPkabMarketlist(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.po_double_validation = "one_step"
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.requester = Users.create({"name": "ML Requester", "login": "ml_requester",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_user").id])]})
        cls.purchaser = Users.create({"name": "ML Purchaser", "login": "ml_purchaser",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_purchasing").id])]})
        cls.other = Users.create({"name": "ML Other", "login": "ml_other",
                                  "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_user").id])]})
        cls.division = cls.env["hr.department"].create({
            "name": "ML Division", "pkab_code": "MLD", "company_id": cls.company.id})
        cls.department = cls.env["hr.department"].create({
            "name": "ML Dept", "parent_id": cls.division.id, "company_id": cls.company.id})
        cls.uom_unit = cls.env.ref("uom.product_uom_unit")
        cls.product = cls.env["product.product"].create({
            "name": "Marketlist Rice 5kg", "type": "consu", "is_storable": True,
            "uom_id": cls.uom_unit.id, "purchase_ok": True})
        cls.vendor = cls.env["res.partner"].create({"name": "Market Vendor"})

    def _marketlist(self, user=None, lines=1):
        user = user or self.requester
        return self.env["pkab.request"].with_user(user).create({
            "request_type": "marketlist",
            "requester_id": user.id,
            "department_id": self.department.id,
            "line_ids": [(0, 0, {"name": self.product.name, "product_id": self.product.id,
                                 "product_qty": 3, "uom_id": self.uom_unit.id})
                         for _ in range(lines)],
        })

    def _buy(self, request):
        request.with_user(self.purchaser).partner_id = self.vendor
        request.with_user(self.purchaser).action_to_buying()
        request.with_user(self.purchaser).action_create_rfq()

    def _receive(self, request, first_only=False):
        for order in request.sudo().purchase_order_ids:
            for picking in order.picking_ids:
                moves = picking.move_ids
                if first_only:
                    moves = moves[:1]
                for move in picking.move_ids:
                    move.quantity = move.product_uom_qty if move in moves else 0
                picking.with_context(skip_backorder=True).button_validate()

    def test_number_uses_marketlist_series(self):
        request = self._marketlist()
        self.assertTrue(request.name.startswith("MLD/ML/"), request.name)
        self.assertTrue(request.name.endswith("/001"), request.name)

    def test_marketlist_line_needs_product(self):
        with self.assertRaises(ValidationError):
            self.env["pkab.request"].with_user(self.requester).create({
                "request_type": "marketlist",
                "requester_id": self.requester.id,
                "department_id": self.department.id,
                "line_ids": [(0, 0, {"name": "Free text", "product_qty": 1,
                                     "uom_id": self.uom_unit.id})],
            })

    def test_submit_skips_department_head(self):
        request = self._marketlist()
        request.with_user(self.requester).action_submit()
        self.assertEqual(request.stage, "fpbd")

    def test_no_funding_stage(self):
        request = self._marketlist()
        request.with_user(self.requester).action_submit()
        with self.assertRaises(UserError):
            request.with_user(self.purchaser).action_to_funding()

    def test_buying_needs_vendor(self):
        request = self._marketlist()
        request.with_user(self.requester).action_submit()
        with self.assertRaises(UserError):
            request.with_user(self.purchaser).action_to_buying()

    def test_full_receipt_closes_marketlist(self):
        request = self._marketlist(lines=2)
        request.with_user(self.requester).action_submit()
        self._buy(request)
        self.assertEqual(request.stage, "buying")
        self._receive(request)
        self.assertEqual(request.stage, "done")

    def test_partial_receipt_stays_in_buying(self):
        request = self._marketlist(lines=2)
        request.with_user(self.requester).action_submit()
        self._buy(request)
        order = request.sudo().purchase_order_ids
        first = order.order_line[:1]
        picking = order.picking_ids
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty if move.purchase_line_id == first else 0
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(request.stage, "buying")

    def test_receiving_the_rest_closes_the_marketlist(self):
        request = self._marketlist(lines=2)
        request.with_user(self.requester).action_submit()
        self._buy(request)
        order = request.sudo().purchase_order_ids
        first = order.picking_ids
        first.move_ids[0].quantity = 3
        first.move_ids[1].quantity = 0
        dialog = first.button_validate()  # asks whether to keep a backorder for the rest
        self.env[dialog["res_model"]].with_context(dialog["context"]).create({}).process()
        self.assertEqual(first.state, "done")
        self.assertEqual(request.stage, "buying")
        rest = self.env["stock.picking"].search([("backorder_id", "=", first.id)])
        self.assertEqual(len(rest), 1, "no backorder for the rest")
        rest.move_ids.quantity = 3
        rest.button_validate()
        self.assertEqual(request.stage, "done")

    def test_other_requester_cannot_see_it(self):
        request = self._marketlist()
        self.assertFalse(self.env["pkab.request"].with_user(self.other).search([("id", "=", request.id)]))

    def test_purchasing_can_reject_with_reason(self):
        request = self._marketlist()
        request.with_user(self.requester).action_submit()
        with self.assertRaises(UserError):
            request.with_user(self.purchaser).action_reject()
        request.with_user(self.purchaser).reject_reason = "Out of stock at vendor"
        request.with_user(self.purchaser).action_reject()
        self.assertEqual(request.stage, "rejected")

    def test_other_requester_cannot_submit(self):
        request = self._marketlist()
        with self.assertRaises((UserError, AccessError)):
            request.with_user(self.other).action_submit()

    def test_requester_creates_a_marketlist_in_the_form(self):
        Request = self.env["pkab.request"].with_user(self.requester).with_context(
            default_request_type="marketlist")
        with Form(Request, view="pkab.view_pkab_request_form") as form:
            form.department_id = self.department
            with form.line_ids.new() as line:
                line.product_id = self.product
                self.assertEqual(line.name, self.product.display_name)
                self.assertEqual(line.uom_id, self.uom_unit)
                line.product_qty = 2
        request = form.record
        self.assertEqual(request.request_type, "marketlist")
        self.assertTrue(request.name.startswith("MLD/ML/"), request.name)
        self.assertEqual(request.line_ids.product_id, self.product)

    def test_marketlist_product_must_be_a_stock_product(self):
        self.product.is_storable = False
        with self.assertRaises(ValidationError):
            self._marketlist()

    def test_short_delivery_without_backorder_closes(self):
        request = self._marketlist()
        request.with_user(self.requester).action_submit()
        self._buy(request)
        picking = request.sudo().purchase_order_ids.picking_ids
        picking.move_ids.quantity = 1
        dialog = picking.button_validate()
        self.env[dialog["res_model"]].with_context(dialog["context"]).create({}).process_cancel_backorder()
        self.assertEqual(request.stage, "done")
        self.assertEqual(request.line_ids.to_issue_qty, 1)
