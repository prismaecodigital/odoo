from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class DanaAdditionalLimit(models.Model):
    """Extra budget for one department and expense account in one month. Approved by the Director
    only; once approved it raises the budget used by the submit check for that month."""

    _name = "dana.additional.limit"
    _description = "Dana Additional Limit"
    _inherit = ["approval.mixin"]
    _order = "id desc"

    name = fields.Char(default="/", copy=False, readonly=True, index=True)
    status = fields.Selection(
        [
            ("draft", "Draft"),
            ("waiting_director", "Waiting for Director"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        tracking=True,
        copy=False,
        readonly=True,
    )
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id", readonly=True)
    requester_id = fields.Many2one("res.users", required=True, default=lambda self: self.env.user,
                                   tracking=True)
    department_id = fields.Many2one("hr.department", string="Department", required=True, tracking=True)
    expense_account_id = fields.Many2one("account.account", string="Expense Account", required=True,
                                         check_company=True)
    amount = fields.Monetary(required=True, currency_field="currency_id", tracking=True)
    date = fields.Date(
        string="Month",
        required=True,
        help="Any date in the month the extra budget applies to.",
    )
    reason = fields.Text(required=True)

    director_approver_id = fields.Many2one(
        "res.users", compute="_compute_director_approver", store=True, readonly=True)
    director_user_id = fields.Many2one("res.users", readonly=True, copy=False, tracking=True)
    director_approval_date = fields.Datetime(readonly=True, copy=False)

    @api.depends("company_id")
    def _compute_director_approver(self):
        for limit in self:
            limit.director_approver_id = self.env["dana.request"].sudo().new(
                {"company_id": limit.company_id.id}
            )._get_director_user()

    @api.constrains("amount")
    def _check_amount(self):
        for limit in self:
            if limit.amount <= 0:
                raise ValidationError(_("The additional limit must be greater than zero."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("dana.additional.limit") or "/"
        return super().create(vals_list)

    def action_submit(self):
        self.ensure_one()
        if self.status != "draft":
            raise UserError(_("Only a draft can be submitted."))
        if not self.director_approver_id:
            raise UserError(_("No Director is set for the company."))
        self.write({"status": "waiting_director", "approval_state": "to_approve"})
        self.env["approval.request"].with_user(self.requester_id)._request(
            self, self.env.ref("dana.approval_flow_additional_director"))
        self.message_post(body=_("Waiting for the Director."))

    def action_cancel(self):
        for limit in self:
            if limit.status not in ("draft", "waiting_director"):
                raise UserError(_("%s can no longer be cancelled.", limit.name))
            for request in limit.sudo().approval_request_ids.filtered(lambda r: r.state == "to_approve"):
                request.with_user(request.requester_id).sudo().action_cancel()
            limit.write({"status": "cancelled", "approval_state": "cancel"})

    def _on_approval_approved(self, request):
        self.write({
            "status": "approved",
            "approval_state": "approved",
            "director_user_id": self.env.user.id,
            "director_approval_date": fields.Datetime.now(),
        })
        self.message_post(body=_("Approved by the Director."))

    def _on_approval_refused(self, request):
        self.write({"status": "rejected", "approval_state": "refused"})
        self.message_post(body=_("Rejected by the Director."))

    def _on_approval_cancelled(self, request):
        pass

    def _on_approval_reset(self):
        pass
