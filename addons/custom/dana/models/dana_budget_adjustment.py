import calendar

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
    """Moves planned budget inside one department: from one expense account and period to another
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
                                   tracking=True, readonly=True)
    department_id = fields.Many2one("hr.department", string="Department", required=True, tracking=True)
    allowed_department_ids = fields.Many2many(
        "hr.department", compute="_compute_allowed_department_ids",
        help="Departments the current user may pick.")
    allowed_account_ids = fields.Many2many(
        "account.account", compute="_compute_allowed_account_ids",
        help="Expense accounts budgeted for the department.")
    division_id = fields.Many2one("hr.department", string="Division", compute="_compute_approvers",
                                  store=True, readonly=True, index=True)
    source_account_id = fields.Many2one("account.account", string="From Account", required=True,
                                        check_company=True, tracking=True)
    source_date_from = fields.Date(string="From Period Start", required=True)
    source_date_to = fields.Date(string="From Period End", required=True)
    adjustment_type = fields.Selection(
        [
            ("account", "Account to account (same period)"),
            ("period", "Period to period (same account)"),
        ],
        string="Adjustment Type",
        default="account",
        required=True,
        tracking=True,
        help="Account to account moves budget between two expense accounts in one period. "
             "Period to period moves budget between two periods of one expense account.",
    )
    target_account_id = fields.Many2one("account.account", string="To Account",
                                        check_company=True, tracking=True)
    target_date_from = fields.Date(string="To Period Start")
    target_date_to = fields.Date(string="To Period End")
    amount = fields.Monetary(required=True, currency_field="currency_id", tracking=True)
    reason = fields.Text(required=True)

    approver_division_head_id = fields.Many2one(
        "res.users", compute="_compute_approvers", store=True, readonly=True)
    director_approver_id = fields.Many2one(
        "res.users", compute="_compute_approvers", store=True, readonly=True)
    division_head_user_id = fields.Many2one("res.users", readonly=True, copy=False, tracking=True)
    division_head_approval_date = fields.Datetime(readonly=True, copy=False)
    director_user_id = fields.Many2one("res.users", readonly=True, copy=False, tracking=True)
    director_approval_date = fields.Datetime(readonly=True, copy=False)

    def _compute_allowed_department_ids(self):
        accessible = self.env["hr.department"]._dana_accessible_departments()
        for adjustment in self:
            adjustment.allowed_department_ids = accessible

    @api.depends("department_id")
    def _compute_allowed_account_ids(self):
        Request = self.env["dana.request"]
        for adjustment in self:
            adjustment.allowed_account_ids = Request._dana_department_account_ids(adjustment.department_id)

    @api.depends("department_id", "company_id")
    def _compute_approvers(self):
        Request = self.env["dana.request"].sudo()
        for adjustment in self:
            if not adjustment.department_id:
                adjustment.division_id = adjustment.approver_division_head_id = False
                adjustment.director_approver_id = False
                continue
            _leader, division, head = Request._resolve_approvers(adjustment.department_id)
            adjustment.division_id = division
            adjustment.approver_division_head_id = head
            adjustment.director_approver_id = Request.new(
                {"company_id": adjustment.company_id.id}
            )._get_director_user()

    @api.constrains("department_id", "source_account_id", "target_account_id")
    def _check_accounts(self):
        Request = self.env["dana.request"]
        for adjustment in self:
            allowed = Request._dana_department_account_ids(adjustment.department_id)
            for account in (adjustment.source_account_id, adjustment.target_account_id):
                if account and account not in allowed:
                    raise ValidationError(
                        _("%s is not budgeted for %s.", account.display_name,
                          adjustment.department_id.name))

    @api.constrains("department_id")
    def _check_department_access(self):
        accessible = self.env["hr.department"]._dana_accessible_departments()
        for adjustment in self:
            if adjustment.department_id not in accessible:
                raise ValidationError(
                    _("You can only adjust budgets of the departments you have access to."))

    @api.constrains("adjustment_type", "source_account_id", "source_date_from", "source_date_to",
                    "target_account_id", "target_date_from", "target_date_to")
    def _check_moves(self):
        for adjustment in self:
            if adjustment.source_date_from > adjustment.source_date_to:
                raise ValidationError(_("The From period must end after it starts."))
            if adjustment.adjustment_type == "account":
                if not adjustment.target_account_id:
                    raise ValidationError(_("Choose the account to move the budget to."))
                if adjustment.target_account_id == adjustment.source_account_id:
                    raise ValidationError(_("Choose two different accounts."))
                if (adjustment.target_date_from, adjustment.target_date_to) != (
                        adjustment.source_date_from, adjustment.source_date_to):
                    raise ValidationError(
                        _("An account adjustment stays in one period: use the same period on both sides."))
            else:
                if not adjustment.target_date_from or not adjustment.target_date_to:
                    raise ValidationError(_("Choose the period to move the budget to."))
                if adjustment.target_date_from > adjustment.target_date_to:
                    raise ValidationError(_("The To period must end after it starts."))
                if adjustment.target_account_id and adjustment.target_account_id != adjustment.source_account_id:
                    raise ValidationError(_("A period adjustment stays on one account."))
                if (adjustment.target_date_from, adjustment.target_date_to) == (
                        adjustment.source_date_from, adjustment.source_date_to):
                    raise ValidationError(_("Choose two different periods."))

    @api.constrains("amount")
    def _check_amount(self):
        for adjustment in self:
            if adjustment.amount <= 0:
                raise ValidationError(_("The adjustment amount must be greater than zero."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            self.env["dana.request"]._check_leader_or_up()
        for vals in vals_list:
            self._fill_adjustment_vals(vals)
            if not self.env.su and vals.get("requester_id", self.env.uid) != self.env.uid:
                raise UserError(_("You can only create a budget adjustment for yourself."))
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

    @staticmethod
    def _snap_to_month(day):
        """A period is a whole month: the start and the end of the month of the picked day."""
        day = fields.Date.to_date(day)
        return day.replace(day=1), day.replace(day=calendar.monthrange(day.year, day.month)[1])

    @api.model
    def _fill_adjustment_vals(self, vals):
        """Keep the sides consistent with the route: an account move shares one period, and a
        period move stays on one account. Periods are snapped to whole months."""
        if vals.get("source_date_from"):
            start, end = self._snap_to_month(vals["source_date_from"])
            vals["source_date_from"], vals["source_date_to"] = start, end
        if vals.get("adjustment_type", "account") == "account":
            vals["target_date_from"] = vals.get("source_date_from")
            vals["target_date_to"] = vals.get("source_date_to")
        else:
            vals.setdefault("target_account_id", vals.get("source_account_id"))
            if vals.get("target_date_from"):
                start, end = self._snap_to_month(vals["target_date_from"])
                vals["target_date_from"], vals["target_date_to"] = start, end

    def write(self, vals):
        if "requester_id" in vals and not self.env.su:
            raise UserError(_("The requester of a budget adjustment cannot be changed."))
        if any(key in vals for key in ("source_date_from", "target_date_from", "adjustment_type")):
            for adjustment in self:
                merged = {
                    "adjustment_type": adjustment.adjustment_type,
                    "source_account_id": adjustment.source_account_id.id,
                    "target_account_id": adjustment.target_account_id.id,
                    "source_date_from": adjustment.source_date_from,
                    "target_date_from": adjustment.target_date_from,
                }
                merged.update(vals)
                self._fill_adjustment_vals(merged)
                update = dict(vals)
                update.update({
                    key: merged[key]
                    for key in ("source_date_from", "source_date_to", "target_date_from",
                                "target_date_to", "target_account_id")
                    if key in merged
                })
                super(DanaBudgetAdjustment, adjustment).write(update)
            return True
        return super().write(vals)

    def action_submit(self):
        self.ensure_one()
        if self.status != "draft":
            raise UserError(_("Only a draft can be submitted."))
        self.env["dana.request"]._check_leader_or_up()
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
