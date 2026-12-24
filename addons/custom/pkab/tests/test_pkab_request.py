from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase


class PkabCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.po_double_validation = "one_step"
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.leader = Users.create({"name": "Dept Head", "login": "pkab_leader",
                                   "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_leader").id])]})
        cls.requester = Users.create({"name": "Requester", "login": "pkab_requester",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_user").id])]})
        cls.purchaser = Users.create({"name": "Purchaser", "login": "pkab_purchaser",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_purchasing").id])]})
        cls.other = Users.create({"name": "Other", "login": "pkab_other",
                                  "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_user").id])]})
        Employee = cls.env["hr.employee"]
        cls.division = cls.env["hr.department"].create({
            "name": "Test Division", "pkab_code": "TDV", "company_id": cls.company.id})
        cls.department = cls.env["hr.department"].create({
            "name": "Test Dept", "parent_id": cls.division.id, "company_id": cls.company.id,
            "manager_id": Employee.create({"name": "Dept Head Emp", "user_id": cls.leader.id,
                                           "company_id": cls.company.id}).id})
        cls.req_employee = Employee.create({"name": "Requester Emp", "user_id": cls.requester.id,
                                            "department_id": cls.department.id,
                                            "company_id": cls.company.id})
        cls.uom_unit = cls.env.ref("uom.product_uom_unit")
        cls.vendor = cls.env["res.partner"].create({"name": "Test Vendor"})

    def _new_request(self, user=None, department=None, lines=1):
        user = user or self.requester
        request = self.env["pkab.request"].with_user(user).create({
            "requester_id": user.id,
            "department_id": (department or self.department).id,
            "line_ids": [(0, 0, {"name": f"Item {i}", "product_qty": 2, "uom_id": self.uom_unit.id})
                         for i in range(lines)],
        })
        return request

    def _stock_receive(self, request):
        """Validate every receipt of the request's RFQs (as the warehouse would)."""
        for order in request.sudo().purchase_order_ids:
            for picking in order.picking_ids:
                for move in picking.move_ids:
                    move.quantity = move.product_uom_qty
                picking.button_validate()


@tagged("post_install", "-at_install")
class TestPkabRequest(PkabCase):

    # Numbering --------------------------------------------------------

    def test_number_uses_division_code(self):
        request = self._new_request()
        self.assertTrue(request.name.startswith("TDV/"), request.name)
        self.assertEqual(request.division_id, self.division)
        self.assertEqual(request.stage, "draft")

    def test_number_counter_is_per_division(self):
        other_division = self.env["hr.department"].create({
            "name": "Other Division", "pkab_code": "OTH", "company_id": self.company.id})
        first = self._new_request()
        other_dept = self.env["hr.department"].create({
            "name": "Other Dept", "parent_id": other_division.id, "company_id": self.company.id})
        second = self._new_request(department=other_dept)
        self.assertTrue(first.name.startswith("TDV/"))
        self.assertTrue(second.name.startswith("OTH/"))
        self.assertTrue(first.name.endswith("/001"), first.name)
        self.assertTrue(second.name.endswith("/001"), second.name)

    def test_number_counter_restarts_every_month(self):
        with freeze_time("2027-01-15"):
            self.assertEqual(self.division._pkab_next_name(), "TDV/2701/001")
            self.assertEqual(self.division._pkab_next_name(), "TDV/2701/002")
        with freeze_time("2027-02-01"):
            self.assertEqual(self.division._pkab_next_name(), "TDV/2702/001")
            self.assertEqual(self.division._pkab_next_name("marketlist"), "TDV/ML/2702/001")

    def test_yearly_counter_from_before_continues(self):
        self.division._pkab_ensure_sequences()
        self.env["ir.sequence.date_range"].create({
            "sequence_id": self.division.pkab_sequence_id.id, "date_from": "2027-01-01",
            "date_to": "2027-12-31", "number_next_actual": 8})
        with freeze_time("2027-06-15"):
            self.assertEqual(self.division._pkab_next_name(), "TDV/2706/008")
            self.assertEqual(self.division._pkab_next_name(), "TDV/2706/009")
        with freeze_time("2027-07-01"):
            self.assertEqual(self.division._pkab_next_name(), "TDV/2707/001")

    def test_no_code_no_request(self):
        no_code = self.env["hr.department"].create({"name": "No Code", "company_id": self.company.id})
        with self.assertRaises(UserError):
            self._new_request(department=no_code)

    # Stages -----------------------------------------------------------

    def test_submit_goes_to_leader_then_purchasing_review(self):
        request = self._new_request()
        request.with_user(self.requester).action_submit()
        self.assertEqual(request.stage, "leader")
        self.assertEqual(request.approval_request_id.state, "to_approve")
        request.with_user(self.leader).action_approve_leader()
        self.assertEqual(request.stage, "fpbd")
        self.assertEqual(request.approval_state, "approved")

    def test_requester_is_leader_skips_leader_stage(self):
        request = self._new_request(user=self.leader)
        request.with_user(self.leader).action_submit()
        self.assertEqual(request.stage, "fpbd")

    def test_only_the_department_head_can_approve(self):
        request = self._new_request()
        request.with_user(self.requester).action_submit()
        with self.assertRaises(UserError):
            request.with_user(self.other).action_approve_leader()
        self.assertEqual(request.stage, "leader")

    def test_submit_needs_items(self):
        request = self.env["pkab.request"].with_user(self.requester).create({
            "requester_id": self.requester.id, "department_id": self.department.id})
        with self.assertRaises(UserError):
            request.with_user(self.requester).action_submit()

    def test_funding_cannot_be_skipped(self):
        request = self._new_request(user=self.leader)
        request.with_user(self.leader).action_submit()
        request.with_user(self.purchaser).partner_id = self.vendor
        with self.assertRaises(UserError):
            request.with_user(self.purchaser).action_to_buying()
        request.with_user(self.purchaser).action_to_funding()
        self.assertEqual(request.stage, "funding")
        request.with_user(self.purchaser).action_to_buying()
        self.assertEqual(request.stage, "buying")

    def test_purchasing_reject_needs_reason(self):
        request = self._new_request(user=self.leader)
        request.with_user(self.leader).action_submit()
        with self.assertRaises(UserError):
            request.with_user(self.purchaser).action_reject()
        request.with_user(self.purchaser).reject_reason = "Not needed"
        request.with_user(self.purchaser).action_reject()
        self.assertEqual(request.stage, "rejected")

    def test_stage_history_is_kept(self):
        request = self._new_request(user=self.leader)
        request.with_user(self.leader).action_submit()
        stages = request.history_ids.mapped("to_stage")
        self.assertEqual(stages, ["draft", "fpbd"])

    # Buying and receiving ---------------------------------------------

    def test_rfq_uses_generic_product_for_free_text(self):
        request = self._new_request(user=self.leader, lines=2)
        request.with_user(self.leader).action_submit()
        request.with_user(self.purchaser).partner_id = self.vendor
        request.with_user(self.purchaser).action_to_funding()
        request.with_user(self.purchaser).action_to_buying()
        request.with_user(self.purchaser).action_create_rfq()
        orders = request.sudo().purchase_order_ids
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders.state, "purchase")
        self.assertEqual(len(orders.order_line), 2)
        self.assertEqual(orders.order_line.product_id.default_code.startswith("PKAB-NS-"), True)
        self.assertEqual(orders.picking_type_id.code, "incoming")

    def test_rfq_needs_vendor(self):
        request = self._new_request(user=self.leader)
        request.with_user(self.leader).action_submit()
        request.with_user(self.purchaser).action_to_funding()
        request.with_user(self.purchaser).partner_id = False
        request.sudo().stage = "buying"
        with self.assertRaises(UserError):
            request.with_user(self.purchaser).action_create_rfq()

    def test_receipt_moves_request_to_confirmation_then_done(self):
        request = self._new_request(user=self.leader, lines=2)
        request.with_user(self.leader).action_submit()
        request.with_user(self.purchaser).partner_id = self.vendor
        request.with_user(self.purchaser).action_to_funding()
        request.with_user(self.purchaser).action_to_buying()
        request.with_user(self.purchaser).action_create_rfq()
        self._stock_receive(request)
        self.assertEqual(request.stage, "receiving")
        request.with_user(self.leader).action_confirm_received()
        self.assertEqual(request.stage, "done")

    def test_partial_receipt_keeps_buying(self):
        request = self._new_request(user=self.leader, lines=2)
        request.with_user(self.leader).action_submit()
        request.with_user(self.purchaser).partner_id = self.vendor
        request.with_user(self.purchaser).action_to_funding()
        request.with_user(self.purchaser).action_to_buying()
        request.with_user(self.purchaser).action_create_rfq()
        order = request.sudo().purchase_order_ids
        picking = order.picking_ids
        first_move = picking.move_ids[:1]
        first_move.quantity = first_move.product_uom_qty
        for move in picking.move_ids - first_move:
            move.quantity = 0
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(request.stage, "buying")

    def test_confirm_receipt_only_by_requester(self):
        request = self._new_request(user=self.leader)
        request.with_user(self.leader).action_submit()
        request.with_user(self.purchaser).partner_id = self.vendor
        request.with_user(self.purchaser).action_to_funding()
        request.with_user(self.purchaser).action_to_buying()
        request.with_user(self.purchaser).action_create_rfq()
        self._stock_receive(request)
        with self.assertRaises(UserError):
            request.with_user(self.other).action_confirm_received()

    def test_items_locked_after_buying(self):
        request = self._new_request(user=self.leader)
        request.with_user(self.leader).action_submit()
        request.with_user(self.purchaser).partner_id = self.vendor
        request.with_user(self.purchaser).action_to_funding()
        request.with_user(self.purchaser).action_to_buying()
        with self.assertRaises(UserError):
            request.line_ids[0].with_user(self.purchaser).product_qty = 5
