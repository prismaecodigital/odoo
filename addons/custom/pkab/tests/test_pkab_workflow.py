from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.pkab.tests.test_pkab_request import PkabCase


@tagged("post_install", "-at_install")
class TestPkabWorkflow(PkabCase):
    """Notices, automatic closing and the server-side guards."""

    def _to_receiving(self):
        request = self._new_request(user=self.leader)
        request.with_user(self.leader).action_submit()
        purchasing = request.with_user(self.purchaser)
        purchasing.partner_id = self.vendor
        purchasing.action_to_funding()
        purchasing.action_to_buying()
        purchasing.action_create_rfq()
        self._stock_receive(request)
        self.assertEqual(request.stage, "receiving")
        return request

    # Approver and access ----------------------------------------------

    def test_department_without_head_uses_the_division_head(self):
        self.division.manager_id = self.department.manager_id
        self.department.manager_id = False
        request = self._new_request()
        self.assertEqual(request.approver_leader_id, self.leader)
        request.with_user(self.requester).action_submit()
        self.assertEqual(request.stage, "leader")

    def test_purchasing_cannot_act_before_the_department_head(self):
        request = self._new_request()
        request.with_user(self.requester).action_submit()
        purchasing = request.with_user(self.purchaser)
        purchasing.reject_reason = "x"
        for action in ("action_approve_leader", "action_to_funding", "action_reject"):
            with self.assertRaises(UserError):
                getattr(purchasing, action)()
        self.assertEqual(request.stage, "leader")

    def test_others_cannot_see_a_request(self):
        request = self._new_request()
        self.assertFalse(self.env["pkab.request"].with_user(self.other).search([("id", "=", request.id)]))
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            request.with_user(self.other).read(["name"])

    # Guards -----------------------------------------------------------

    def test_requester_cannot_set_the_stage(self):
        request = self._new_request()
        with self.assertRaises(UserError):
            request.with_user(self.requester).write({"stage": "done"})
        with self.assertRaises(UserError):
            self.env["pkab.request"].with_user(self.requester).with_context(default_stage="buying").create({
                "department_id": self.department.id})

    def test_requester_cannot_do_purchasing_steps(self):
        request = self._new_request(user=self.leader)
        own = request.with_user(self.leader)
        own.action_submit()
        with self.assertRaises(UserError):
            own.action_to_funding()
        own.reject_reason = "x"
        with self.assertRaises(UserError):
            own.action_reject()
        request.with_user(self.purchaser).action_to_funding()
        request.with_user(self.purchaser).partner_id = self.vendor
        with self.assertRaises(UserError):
            own.action_to_buying()
        self.assertEqual(request.stage, "funding")

    def test_closed_request_is_locked(self):
        request = self._to_receiving()
        request.with_user(self.leader).action_confirm_received()
        for user, vals in ((self.leader, {"description": "x"}), (self.purchaser, {"partner_id": False})):
            with self.assertRaises(UserError):
                request.with_user(user).write(vals)

    # Notices ----------------------------------------------------------

    def test_notices_follow_the_stage_and_are_mailed(self):
        self.requester.write({"email": "requester@example.com", "notification_type": "email"})
        request = self._new_request()
        request.with_user(self.requester).action_submit()
        request.with_user(self.leader).action_approve_leader()
        self.assertIn(self.purchaser, request.activity_ids.user_id)
        request.with_user(self.purchaser).action_to_funding()
        self.assertEqual(request.activity_ids.user_id, self.requester)
        mailed = self.env["mail.notification"].search([
            ("res_partner_id", "=", self.requester.partner_id.id), ("notification_type", "=", "email"),
            ("mail_message_id.model", "=", "pkab.request"), ("mail_message_id.res_id", "=", request.id)])
        self.assertTrue(mailed)
        request.with_user(self.purchaser).partner_id = self.vendor
        request.with_user(self.purchaser).action_to_buying()
        self.assertFalse(request.activity_ids)

    def test_requester_is_told_about_a_rejection(self):
        request = self._new_request()
        request.with_user(self.requester).action_submit()
        request.with_user(self.leader).action_approve_leader()
        request.with_user(self.purchaser).reject_reason = "Too expensive"
        request.with_user(self.purchaser).action_reject()
        self.assertEqual(request.activity_ids.user_id, self.requester)
        self.assertIn("Too expensive", request.activity_ids.summary)

    def test_requester_is_told_about_a_refusal(self):
        request = self._new_request()
        request.with_user(self.requester).action_submit()
        request.with_user(self.leader).action_approval_refuse("Not now")
        self.assertEqual(request.stage, "rejected")
        self.assertEqual(request.activity_ids.user_id, self.requester)

    def test_core_reminders_are_off(self):
        request = self._new_request(user=self.leader)
        request.with_user(self.leader).action_submit()
        self.vendor.receipt_reminder_email = True
        purchasing = request.with_user(self.purchaser)
        purchasing.partner_id = self.vendor
        purchasing.action_to_funding()
        purchasing.action_to_buying()
        purchasing.action_create_rfq()
        order = request.sudo().purchase_order_ids
        self.assertEqual(len(order), 1)
        self.assertFalse(order.receipt_reminder_email)
        line = order.order_line[:1]
        order._create_update_date_activity([(line, line.date_planned + timedelta(days=2))])
        self.assertFalse(order.activity_ids)

    # Closing imported requests ----------------------------------------

    def test_purchasing_closes_imported_requests_without_receipt(self):
        requests = self._new_request() | self._new_request()
        requests.sudo().write({"legacy_code": "OLD", "stage": "buying"})
        with self.assertRaises(UserError):
            requests[0].with_user(self.requester).action_close_imported()
        requests.with_user(self.purchaser).action_close_imported()
        self.assertEqual(requests.mapped("stage"), ["done", "done"])
        self.assertFalse(requests.sudo().purchase_order_ids)
        self.assertEqual(requests[0].sudo().history_ids[-1:].user_id, self.purchaser)

    def test_close_without_receipt_is_for_imported_requests_only(self):
        new, ordered = self._new_request(), self._new_request()
        (new | ordered).sudo().stage = "buying"
        ordered.sudo().write({"legacy_code": "OLD", "partner_id": self.vendor.id})
        ordered.with_user(self.purchaser).action_create_rfq()
        for request in (new, ordered):
            with self.assertRaises(UserError):
                request.with_user(self.purchaser).action_close_imported()
            self.assertEqual(request.stage, "buying")

    # Automatic closing ------------------------------------------------

    def test_unconfirmed_receipt_closes_after_three_days(self):
        old, recent = self._to_receiving(), self._to_receiving()
        self.env.invalidate_all()
        step = old.sudo().history_ids.filtered(lambda s: s.to_stage == "receiving")
        self.assertEqual(len(step), 1)
        step.date = fields.Datetime.now() - timedelta(days=3, minutes=1)
        self.env.ref("pkab.ir_cron_auto_complete").ir_actions_server_id.run()
        self.assertEqual(old.stage, "done")
        self.assertEqual(recent.stage, "receiving")
