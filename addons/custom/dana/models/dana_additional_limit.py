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
                                   tracking=True, readonly=True)
    department_id = fields.Many2one("hr.department", string="Department", required=True, tracking=True)
    allowed_department_ids = fields.Many2many(
        "hr.department", compute="_compute_allowed_department_ids",
        help="Departments the current user may pick.")
    allowed_account_ids = fields.Many2many(
        "account.account", compute="_compute_allowed_account_ids",
        help="Expense accounts budgeted for the department.")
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

    def _compute_allowed_department_ids(self):
        accessible = self.env["hr.department"]._dana_accessible_departments()
        for limit in self:
            limit.allowed_department_ids = accessible

    @api.depends("department_id")
    def _compute_allowed_account_ids(self):
        Request = self.env["dana.request"]
        for limit in self:
            limit.allowed_account_ids = Request._dana_department_account_ids(limit.department_id)

    @api.constrains("department_id", "expense_account_id")
    def _check_department_and_account(self):
        allowed = self.env["dana.request"]._dana_department_account_ids
        accessible = self.env["hr.department"]._dana_accessible_departments()
        for limit in self:
            if limit.department_id not in accessible:
                raise ValidationError(
                    _("You can only set limits for the departments you have access to."))
            if limit.expense_account_id not in allowed(limit.department_id):
                raise ValidationError(
                    _("%s is not budgeted for %s.", limit.expense_account_id.display_name,
                      limit.department_id.name))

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

    @staticmethod
    def _month_start(day):
        """The limit applies to a whole month: it is stored on the 1st of that month."""
        return fields.Date.to_date(day).replace(day=1)

    def write(self, vals):
        if "requester_id" in vals and not self.env.su:
            raise UserError(_("The requester of an additional limit cannot be changed."))
        if vals.get("date"):
            vals = dict(vals, date=self._month_start(vals["date"]))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            self.env["dana.request"]._check_leader_or_up()
        for vals in vals_list:
            if vals.get("date"):
                vals["date"] = self._month_start(vals["date"])
            if not self.env.su and vals.get("requester_id", self.env.uid) != self.env.uid:
                raise UserError(_("You can only create an additional limit for yourself."))
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("dana.additional.limit") or "/"
        return super().create(vals_list)

    def action_submit(self):
        self.ensure_one()
        if self.status != "draft":
            raise UserError(_("Only a draft can be submitted."))
        self.env["dana.request"]._check_leader_or_up()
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
