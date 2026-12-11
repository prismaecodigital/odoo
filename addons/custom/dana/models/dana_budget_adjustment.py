from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

ADJUSTMENT_STATUS = [
    ("draft", "Draft"),
    ("waiting_division_head", "Waiting for Division Head"),
    ("waiting_director", "Waiting for Director"),
    ("approved", "Approved"),
    ("rejected", "Rejected"),
    ("cancelled", "Cancelled"),
]

ADJUSTMENT_FLOW_XMLIDS = {
    "waiting_division_head": "dana.approval_flow_adjust_division_head",
    "waiting_director": "dana.approval_flow_adjust_director",
}


class DanaBudgetAdjustment(models.Model):
    """Moves planned budget from one department to another inside one division, for one expense
    account and period. Approved adjustments change the budget the submit check uses."""

    _name = "dana.budget.adjustment"
    _description = "Dana Budget Adjustment"
    _inherit = ["approval.mixin"]
    _order = "id desc"

    name = fields.Char(default="/", copy=False, readonly=True, index=True)
    status = fields.Selection(ADJUSTMENT_STATUS, default="draft", required=True, tracking=True,
                              copy=False, readonly=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id", readonly=True)
    requester_id = fields.Many2one("res.users", required=True, default=lambda self: self.env.user,
                                   tracking=True)
    source_department_id = fields.Many2one("hr.department", string="From Department", required=True,
                                           tracking=True)
    target_department_id = fields.Many2one("hr.department", string="To Department", required=True,
                                           tracking=True)
    division_id = fields.Many2one("hr.department", string="Division", compute="_compute_approvers",
                                  store=True, readonly=True, index=True)
    expense_account_id = fields.Many2one("account.account", string="Expense Account", required=True,
                                         check_company=True)
    amount = fields.Monetary(required=True, currency_field="currency_id", tracking=True)
    date_from = fields.Date(string="Period From", required=True)
    date_to = fields.Date(string="Period To", required=True)
    reason = fields.Text(required=True)

    approver_division_head_id = fields.Many2one(
        "res.users", compute="_compute_approvers", store=True, readonly=True)
    director_approver_id = fields.Many2one(
        "res.users", compute="_compute_approvers", store=True, readonly=True)
    division_head_user_id = fields.Many2one("res.users", readonly=True, copy=False, tracking=True)
    division_head_approval_date = fields.Datetime(readonly=True, copy=False)
    director_user_id = fields.Many2one("res.users", readonly=True, copy=False, tracking=True)
    director_approval_date = fields.Datetime(readonly=True, copy=False)

    @api.depends("source_department_id", "company_id")
    def _compute_approvers(self):
        Request = self.env["dana.request"].sudo()
        for adjustment in self:
            if not adjustment.source_department_id:
                adjustment.division_id = adjustment.approver_division_head_id = False
                adjustment.director_approver_id = False
                continue
            _leader, division, head = Request._resolve_approvers(adjustment.source_department_id)
            adjustment.division_id = division
            adjustment.approver_division_head_id = head
            adjustment.director_approver_id = Request.new(
                {"company_id": adjustment.company_id.id}
            )._get_director_user()

    @api.constrains("source_department_id", "target_department_id", "division_id")
    def _check_same_division(self):
        for adjustment in self:
            if adjustment.source_department_id == adjustment.target_department_id:
                raise ValidationError(_("The source and target departments must be different."))
            target_division = self.env["dana.request"].sudo()._resolve_approvers(
                adjustment.target_department_id)[1]
            if target_division != adjustment.division_id:
                raise ValidationError(
                    _("A budget adjustment stays inside one division: %s and %s are in different divisions.",
                      adjustment.source_department_id.name, adjustment.target_department_id.name))

    @api.constrains("amount", "date_from", "date_to")
    def _check_amount_and_period(self):
        for adjustment in self:
            if adjustment.amount <= 0:
                raise ValidationError(_("The adjustment amount must be greater than zero."))
            if adjustment.date_from > adjustment.date_to:
                raise ValidationError(_("The period must end after it starts."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("dana.budget.adjustment") or "/"
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------

    def _next_stage(self, after=None):
        """Division head, then Director. A stage is skipped when its approver is missing, is the
        requester, or already approved an earlier stage of this adjustment."""
        self.ensure_one()
        seen = {self.requester_id.id}
        if self.division_head_user_id:
            seen.add(self.division_head_user_id.id)
        stages = [
            ("waiting_division_head", self.approver_division_head_id),
            ("waiting_director", self.director_approver_id),
        ]
        started = after is None
        for status, approver in stages:
            if not started:
                started = status == after
                continue
            if approver and approver.id not in seen:
                return status, approver
        return None

    def _advance(self, after=None):
        self.ensure_one()
        step = self._next_stage(after)
        if not step:
            self.write({"status": "approved", "approval_state": "approved"})
            self.message_post(body=_("Approved. The budget is adjusted."))
            return
        status, approver = step
        if not approver:
            raise UserError(_("No approver is set for the step '%s'.", status))
        self.write({"status": status, "approval_state": "to_approve"})
        self.env["approval.request"].with_user(self.requester_id)._request(
            self, self.env.ref(ADJUSTMENT_FLOW_XMLIDS[status]))
        self.message_post(body=_("Waiting for approval."))

    def action_submit(self):
        self.ensure_one()
        if self.status != "draft":
            raise UserError(_("Only a draft can be submitted."))
        if not self.env.user.has_group("dana.group_dana_user"):
            raise UserError(_("You are not allowed to submit a budget adjustment."))
        self._advance()

    def action_cancel(self):
        for adjustment in self:
            if adjustment.status not in ("draft", "waiting_division_head", "waiting_director"):
                raise UserError(_("%s can no longer be cancelled.", adjustment.name))
            for request in adjustment.sudo().approval_request_ids.filtered(lambda r: r.state == "to_approve"):
                request.with_user(request.requester_id).sudo().action_cancel()
            adjustment.write({"status": "cancelled", "approval_state": "cancel"})

    def _on_approval_approved(self, request):
        stage = self.status
        if stage == "waiting_division_head":
            self.write({"division_head_user_id": self.env.user.id,
                        "division_head_approval_date": fields.Datetime.now()})
            self._advance(after=stage)
        elif stage == "waiting_director":
            self.write({"director_user_id": self.env.user.id,
                        "director_approval_date": fields.Datetime.now()})
            self._advance(after=stage)

    def _on_approval_refused(self, request):
        self.write({"status": "rejected", "approval_state": "refused"})
        self.message_post(body=_("Rejected."))

    def _on_approval_cancelled(self, request):
        pass

    def _on_approval_reset(self):
        pass
