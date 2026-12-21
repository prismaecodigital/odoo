import calendar

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

DANA_STATUS = [
    ("draft", "Draft"),
    ("waiting_leader", "Waiting for Department Head"),
    ("waiting_division_head", "Waiting for Division Head"),
    ("waiting_director", "Waiting for Director"),
    ("waiting_finance_manager", "Waiting for Finance Manager"),
    ("waiting_finance_process", "Waiting for Finance Process"),
    ("waiting_user_realization", "Waiting for User Realization"),
    ("waiting_leader_realization", "Waiting for Department Head"),
    ("waiting_finance_settlement", "Waiting for Finance"),
    ("done", "Done"),
    ("rejected", "Rejected"),
    ("cancelled", "Cancelled"),
]

REALIZED_STATUSES = (
    "waiting_user_realization",
    "waiting_leader_realization",
    "waiting_finance_settlement",
    "done",
)

# Each approval stage is one om_approval request, using the flow of the same name in data/approval_flows.xml.
APPROVAL_FLOW_XMLIDS = {
    "waiting_leader": "dana.approval_flow_leader",
    "waiting_division_head": "dana.approval_flow_division_head",
    "waiting_director": "dana.approval_flow_director",
    "waiting_finance_manager": "dana.approval_flow_finance_manager",
    "waiting_leader_realization": "dana.approval_flow_realization",
}

# Stage -> (approver field, approval date field), written when the stage is approved.
STAGE_FIELDS = {
    "waiting_leader": ("leader_user_id", "leader_approval_date"),
    "waiting_division_head": ("division_head_user_id", "division_head_approval_date"),
    "waiting_director": ("director_user_id", "director_approval_date"),
    "waiting_finance_manager": ("finance_manager_user_id", "finance_manager_approval_date"),
    "waiting_leader_realization": ("realization_leader_user_id", "realization_leader_approval_date"),
}


class DanaRequest(models.Model):
    _name = "dana.request"
    _description = "Cash Outflow Request"
    _inherit = ["approval.mixin"]  # brings mail.thread and mail.activity.mixin
    _order = "request_date desc, id desc"
    _check_company_auto = True

    name = fields.Char(default="/", copy=False, readonly=True, index=True)
    status = fields.Selection(
        DANA_STATUS,
        default="draft",
        required=True,
        tracking=True,
        copy=False,
        readonly=True,
    )

    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        related="company_id.currency_id",
        store=True,
        readonly=True,
    )
    requester_id = fields.Many2one(
        "res.users",
        string="Requester",
        required=True,
        default=lambda self: self.env.user,
        tracking=True,
    )
    department_id = fields.Many2one(
        "hr.department",
        compute="_compute_department",
        store=True,
        readonly=True,
        tracking=True,
    )
    division_id = fields.Many2one(
        "hr.department",
        string="Division",
        compute="_compute_approvers",
        store=True,
        readonly=True,
        index=True,
    )
    approver_leader_id = fields.Many2one(
        "res.users",
        string="Department Head (approver)",
        compute="_compute_approvers",
        store=True,
        readonly=True,
        help="The nearest manager above the request's department.",
    )
    approver_division_head_id = fields.Many2one(
        "res.users",
        string="Division Head (approver)",
        compute="_compute_approvers",
        store=True,
        readonly=True,
        help="The manager of the division node the request belongs to.",
    )
    request_date = fields.Date(
        default=fields.Date.context_today,
        required=True,
        index=True,
        tracking=True,
    )
    purpose = fields.Text(required=True)

    line_ids = fields.One2many("dana.request.line", "request_id", string="Items", copy=True)
    amount_requested = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        tracking=True,
    )
    amount_realized = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        tracking=True,
    )
    difference = fields.Monetary(
        compute="_compute_difference",
        store=True,
        currency_field="currency_id",
        readonly=True,
        help="Positive: refund due to the company. Negative: reimbursement due to the employee.",
    )
    director_required = fields.Boolean(
        compute="_compute_director_required",
        string="Director Approval Required",
        readonly=True,
        help="Only requests from a division flagged for director approval (e.g. Corporate).",
    )

    bank_name = fields.Char(string="Bank")
    bank_account_number = fields.Char(string="Account Number")
    bank_account_holder = fields.Char(string="Account Holder")

    realization_date = fields.Date(readonly=True, copy=False)
    realization_note = fields.Text(copy=False)
    receipt_attachment_ids = fields.Many2many(
        "ir.attachment",
        "dana_request_receipt_rel",
        "request_id",
        "attachment_id",
        string="Receipts",
        copy=False,
    )

    code_voucher = fields.Char(
        string="Payment Voucher (BKK)",
        copy=False,
        tracking=True,
        help="Generated on create when left empty. A voucher number typed by the user is kept.",
    )
    code_voucher_lrd = fields.Char(
        string="Realization Voucher (JV)",
        readonly=True,
        copy=False,
        tracking=True,
        help="Generated when the realization is approved.",
    )
    transact_type = fields.Selection(
        [("CASH", "Cash"), ("TRANSFER", "Transfer")],
        string="Transaction Type",
        required=True,
        default="TRANSFER",
        tracking=True,
    )
    lampiran_ids = fields.Many2many(
        "ir.attachment",
        "dana_request_lampiran_rel",
        "request_id",
        "attachment_id",
        string="Supporting Documents",
        copy=False,
    )
    bukti_transfer_ids = fields.Many2many(
        "ir.attachment",
        "dana_request_bukti_transfer_rel",
        "request_id",
        "attachment_id",
        string="Transfer Proof",
        copy=False,
    )
    history_ids = fields.One2many(
        "dana.status.history", "request_id", string="Status History", copy=False
    )

    is_dana_finance = fields.Boolean(compute="_compute_is_dana_finance")
    can_submit_realization = fields.Boolean(
        compute="_compute_can_submit_realization",
        help="The requester or their department head may submit the realization.",
    )
    processed_date = fields.Date(
        string="Processed Date",
        tracking=True,
        help="Date the request was processed. When set, the budget month uses this date.",
    )
    budget_date = fields.Date(
        string="Budget Date",
        compute="_compute_budget_date",
        store=True,
        index=True,
        help="Date that decides the budget period: processed date if set, otherwise request date.",
    )

    journal_id = fields.Many2one(
        "account.journal",
        string="Cash/Bank Journal",
        required=True,
        check_company=True,
        default=lambda self: self._default_journal(),
    )
    advance_account_id = fields.Many2one(
        "account.account",
        string="Employee Advance Account",
        required=True,
        check_company=True,
        default=lambda self: self._default_account("advance"),
    )
    advance_move_id = fields.Many2one(
        "account.move",
        string="Cash Advance Entry",
        readonly=True,
        copy=False,
    )
    settlement_move_id = fields.Many2one(
        "account.move",
        string="Settlement Entry",
        readonly=True,
        copy=False,
    )

    # Who actually approved each stage (set when the stage is approved).
    leader_user_id = fields.Many2one(
        "res.users", string="Approved by Department Head", readonly=True, copy=False, tracking=True
    )
    leader_approval_date = fields.Datetime(readonly=True, copy=False, tracking=True)
    division_head_user_id = fields.Many2one(
        "res.users", string="Approved by Division Head", readonly=True, copy=False, tracking=True
    )
    division_head_approval_date = fields.Datetime(readonly=True, copy=False, tracking=True)
    director_user_id = fields.Many2one(
        "res.users", string="Approved by Director", readonly=True, copy=False, tracking=True
    )
    director_approval_date = fields.Datetime(readonly=True, copy=False, tracking=True)
    finance_manager_user_id = fields.Many2one(
        "res.users", string="Approved by Finance Manager", readonly=True, copy=False, tracking=True
    )
    finance_manager_approval_date = fields.Datetime(
        readonly=True, copy=False, tracking=True
    )
    finance_staff_user_id = fields.Many2one(
        "res.users", string="Disbursed by", readonly=True, copy=False, tracking=True
    )
    transfer_date = fields.Datetime(readonly=True, copy=False, tracking=True)
    realization_leader_user_id = fields.Many2one(
        "res.users", string="Receipts Verified by", readonly=True, copy=False, tracking=True
    )
    realization_leader_approval_date = fields.Datetime(
        readonly=True, copy=False, tracking=True
    )
    settlement_user_id = fields.Many2one(
        "res.users", string="Settled by", readonly=True, copy=False, tracking=True
    )
    settlement_date = fields.Datetime(readonly=True, copy=False, tracking=True)

    rejection_reason = fields.Text(copy=False)
    finance_note = fields.Text(copy=False)
    tax_verified = fields.Boolean(copy=False)

    # ------------------------------------------------------------------
    # Defaults and computes
    # ------------------------------------------------------------------

    @api.model
    def _default_journal(self):
        company = self.env.company
        if company.dana_journal_id:
            return company.dana_journal_id
        # A default, not data the requester reads: looked up with elevated rights, since
        # requesters have no access to journals.
        return self.env["account.journal"].sudo().search(
            [("company_id", "=", company.id), ("type", "in", ("bank", "cash"))],
            limit=1,
        )

    @api.model
    def _default_account(self, kind):
        company = self.env.company
        if kind == "advance" and company.dana_advance_account_id:
            return company.dana_advance_account_id
        if kind == "expense" and company.dana_expense_account_id:
            return company.dana_expense_account_id
        account_types = (
            ("asset_current",) if kind == "advance" else ("expense", "expense_direct_cost")
        )
        return self.env["account.account"].search(
            [
                ("company_ids", "in", company.ids),
                ("account_type", "in", account_types),
            ],
            limit=1,
        )

    @api.depends("requester_id", "company_id")
    def _compute_department(self):
        Employee = self.env["hr.employee"].sudo()
        for request in self:
            employee = Employee.search(
                [
                    ("user_id", "=", request.requester_id.id),
                    ("company_id", "=", request.company_id.id),
                ],
                limit=1,
            )
            request.department_id = employee.department_id

    @api.depends(
        "department_id",
        "department_id.parent_id",
        "department_id.manager_id",
        "department_id.manager_id.user_id",
    )
    def _compute_approvers(self):
        for request in self:
            leader, division, head = self._resolve_approvers(request.department_id)
            request.approver_leader_id = leader
            request.division_id = division
            request.approver_division_head_id = head

    @api.model
    @api.model
    def _check_leader_or_up(self):
        """Department heads and above: Department Head, Director and the finance roles."""
        if self.env.su:
            return
        roles = (
            "dana.group_dana_leader",
            "dana.group_dana_director",
            "dana.group_dana_finance_manager",
            "dana.group_dana_finance_staff",
        )
        if not any(self.env.user.has_group(xmlid) for xmlid in roles):
            raise UserError(_("Only department heads and above can do this."))

    @api.model
    def _dana_department_account_ids(self, department):
        """Expense accounts budgeted for a department, on any budget period."""
        analytic = department.sudo().analytic_account_id if department else False
        if not analytic:
            return self.env["account.account"]
        lines = self.env["account.budget.line"].sudo().search([
            ("analytic_account_id", "=", analytic.id),
            ("budget_state", "in", ("confirm", "validate", "done")),
        ])
        return lines.mapped("position_id.account_ids")

    def _resolve_approvers(self, department):
        """Department head = nearest manager from the department upward.
        Division head = manager of the top-level node of the department's tree."""
        User = self.env["res.users"]
        if not department:
            return User, self.env["hr.department"], User
        department = department.sudo()
        leader = User
        node = department
        while node and not leader:
            leader = node.manager_id.user_id
            node = node.parent_id
        division = department
        while division.parent_id:
            division = division.parent_id
        head = division.manager_id.user_id
        return leader, division, head

    @api.depends("division_id.dana_requires_director")
    def _compute_director_required(self):
        for request in self:
            request.director_required = bool(request.division_id.dana_requires_director)

    director_approver_id = fields.Many2one(
        "res.users", compute="_compute_stage_approvers", readonly=True,
        help="Approver of the director stage (Corporate division only).",
    )
    finance_manager_approver_id = fields.Many2one(
        "res.users", compute="_compute_stage_approvers", readonly=True,
    )
    finance_staff_approver_id = fields.Many2one(
        "res.users", compute="_compute_stage_approvers", readonly=True,
    )
    realization_approver_id = fields.Many2one(
        "res.users", compute="_compute_stage_approvers", readonly=True,
        help="Verifies the receipts: the department head, or the division head when the department head "
             "is the requester.",
    )

    @api.depends(
        "company_id",
        "requester_id",
        "division_id",
        "approver_leader_id",
        "approver_division_head_id",
    )
    def _compute_stage_approvers(self):
        for request in self:
            request.director_approver_id = (
                request._get_director_user() if request.director_required else False
            )
            request.finance_manager_approver_id = request._get_finance_manager_user()
            request.finance_staff_approver_id = request._get_finance_staff_user()
            request.realization_approver_id = request._realization_approver()

    @api.depends("line_ids.amount", "line_ids.real_amount")
    def _compute_amounts(self):
        for request in self:
            request.amount_requested = sum(request.line_ids.mapped("amount"))
            request.amount_realized = sum(request.line_ids.mapped("real_amount"))

    @api.depends("amount_requested", "amount_realized", "status")
    def _compute_difference(self):
        for request in self:
            if request.status in REALIZED_STATUSES:
                request.difference = request.currency_id.round(
                    request.amount_requested - request.amount_realized
                )
            else:
                request.difference = 0.0

    def _assign_request_name(self):
        """Number the request as <division code>/YYMM/NNN, per division and month."""
        for request in self:
            if not request.division_id:
                raise UserError(_("The requester needs a department in a division before a request can be numbered."))
            sequence = request.division_id._dana_request_sequence()
            request.sudo().name = sequence.next_by_id(sequence_date=request.request_date)

    def _compute_is_dana_finance(self):
        is_finance = self._is_dana_finance_user()
        for request in self:
            request.is_dana_finance = is_finance

    def _is_dana_finance_user(self):
        user = self.env.user
        return self.env.su or user.has_group("dana.group_dana_finance_manager") or user.has_group(
            "dana.group_dana_finance_staff")

    @api.constrains("request_date")
    def _check_request_date(self):
        today = fields.Date.context_today(self)
        for request in self:
            if request.request_date and request.request_date < today:
                raise ValidationError(_("The request date cannot be before today."))

    @api.depends("processed_date", "request_date")
    def _compute_budget_date(self):
        for request in self:
            request.budget_date = request.processed_date or request.request_date

    @api.model_create_multi
    def create(self, vals_list):
        sequence = self.env["ir.sequence"]
        for vals in vals_list:
            requester = vals.get("requester_id")
            if requester and requester != self.env.uid and not self.env.su:
                raise UserError(_("A request must be created by its requester."))
        for vals in vals_list:
            if not vals.get("code_voucher"):
                vals["code_voucher"] = sequence.next_by_code(
                    "dana.request.voucher",
                    sequence_date=fields.Date.to_date(vals.get("request_date"))
                    or fields.Date.context_today(self),
                ) or False
        requests = super().create(vals_list)
        for request in requests:
            if request.name == "/":
                request._assign_request_name()
        self.env["dana.status.history"].sudo().create([
            {"request_id": request.id, "to_status": request.status} for request in requests
        ])
        return requests

    # ------------------------------------------------------------------
    # Workflow helpers
    # ------------------------------------------------------------------

    def _status_label(self, status=None):
        self.ensure_one()
        return dict(self._fields["status"].selection).get(status or self.status, "")

    def _ensure_status(self, *allowed):
        self.ensure_one()
        if self.status not in allowed:
            raise UserError(
                _(
                    "This action is not allowed while request %(name)s is in status "
                    "'%(status)s'.",
                    name=self.name,
                    status=self._status_label(),
                )
            )

    def _check_group(self, *xmlids):
        if not any(self.env.user.has_group(xmlid) for xmlid in xmlids):
            raise UserError(_("You are not allowed to perform this action."))

    def _schedule_activity(self, user, summary):
        self.ensure_one()
        self.activity_ids.unlink()
        if not user:
            raise UserError(_("No approver is configured for the next step."))
        self.activity_schedule(
            "mail.mail_activity_data_todo",
            user_id=user.id,
            summary=summary,
            note=_("Request %(name)s: %(purpose)s", name=self.name, purpose=self.purpose or ""),
        )

    def _get_group_user(self, xmlid):
        group = self.env.ref(xmlid, raise_if_not_found=False)
        if not group:
            return self.env["res.users"]
        users = group.user_ids.filtered(
            lambda user: user.active and self.company_id in user.company_ids
        )
        admin_ids = {
            self.env.ref("base.user_root").id,
            self.env.ref("base.user_admin").id,
        }
        return (users.filtered(lambda user: user.id not in admin_ids) or users)[:1]

    def _get_director_user(self):
        self.ensure_one()
        return self.company_id.dana_director_user_id or self._get_group_user(
            "dana.group_dana_director"
        )

    def _get_finance_manager_user(self):
        self.ensure_one()
        return self.company_id.dana_finance_manager_user_id or self._get_group_user(
            "dana.group_dana_finance_manager"
        )

    def _get_finance_staff_user(self):
        self.ensure_one()
        return self.company_id.dana_finance_staff_user_id or self._get_group_user(
            "dana.group_dana_finance_staff"
        )

    def _approval_stages(self):
        """Ordered approval stages before finance: (status, approver)."""
        self.ensure_one()
        stages = [
            ("waiting_leader", self.approver_leader_id),
            ("waiting_division_head", self.approver_division_head_id),
        ]
        if self.director_required:
            stages.append(("waiting_director", self.director_approver_id))
        return stages

    def _next_approval_step(self, after=None):
        """The next stage that applies: a stage is skipped when its approver is missing,
        is the requester, or already approved an earlier stage of this request."""
        self.ensure_one()
        seen = {self.requester_id.id}
        seen |= {
            user.id
            for user in (self.leader_user_id, self.division_head_user_id, self.director_user_id)
            if user
        }
        started = after is None
        for status, approver in self._approval_stages():
            if not started:
                started = status == after
                continue
            if approver and approver.id not in seen:
                return status, approver
        return None

    def _start_stage(self, status, approver):
        """Open the approval stage `status`: one om_approval request, approved by `approver`."""
        self.ensure_one()
        if not approver:
            raise UserError(
                _("No approver is set for the step '%s'.", self._status_label(status))
            )
        flow = self.env.ref(APPROVAL_FLOW_XMLIDS[status])
        self.activity_ids.unlink()
        self.write({"status": status, "approval_state": "to_approve"})
        self.env["approval.request"].with_user(self.requester_id)._request(self, flow)
        self.message_post(body=_("Waiting for %s.", self._status_label(status)))

    def _advance_approval(self, after=None):
        self.ensure_one()
        step = self._next_approval_step(after)
        if step:
            self._start_stage(*step)
        else:
            self._start_stage("waiting_finance_manager", self.finance_manager_approver_id)

    def _realization_approver(self):
        """Realization is verified by the department head, or the division head when the
        department head is the requester."""
        self.ensure_one()
        for user in (self.approver_leader_id, self.approver_division_head_id):
            if user and user != self.requester_id:
                return user
        return self.env["res.users"]

    def _cancel_open_approvals(self):
        """Withdraw the approval stage waiting now, e.g. when the request is rejected."""
        for request in self.sudo().approval_request_ids.filtered(lambda r: r.state == "to_approve"):
            request.with_user(request.requester_id).sudo().action_cancel()

    # ------------------------------------------------------------------
    # Stage 1: submit (approvals 1-4 run in om_approval)
    # ------------------------------------------------------------------

    def action_submit(self):
        self.ensure_one()
        self._check_group("dana.group_dana_user")
        self._ensure_status("draft")
        if not self.requester_id:
            raise UserError(_("Your user is not linked to an employee record."))
        if not self.line_ids:
            raise UserError(_("Add at least one item to the request."))
        if any(line.amount <= 0 for line in self.line_ids):
            raise UserError(_("Every item must have an amount greater than zero."))
        if not self.approver_leader_id and not self.approver_division_head_id:
            raise UserError(
                _(
                    "No approver is set for the department of this request. Set a manager "
                    "on the department or its division."
                )
            )
        self._check_budget()
        self.message_post(body=_("Submitted for approval."))
        self._advance_approval()

    def _check_budget(self):
        """Each item must fit the planned budget of the department for its expense account in the
        budget period. Requests in progress or approved count; rejected, cancelled and draft
        requests do not. Items on the same account are checked together."""
        self.ensure_one()
        account = self.department_id.analytic_account_id
        if not account:
            raise UserError(
                _("Department %s has no budget account yet.", self.department_id.name)
            )
        by_account = {}
        for line in self.line_ids:
            by_account[line.account_id] = by_account.get(line.account_id, 0.0) + line.amount
        self._check_budget_accounts(account, by_account)

    def _budget_position(self, account, expense_account):
        """Planned budget and committed spend for this request's department, account and period.

        Planned includes approved adjustments and additional limits. Committed counts other open
        requests at the amount requested, realized requests at the amount spent, and excludes this
        request. Returns (planned, committed, budget_lines); no lines means no covering budget."""
        lines = self.env["account.budget.line"].sudo().search([
            ("analytic_account_id", "=", account.id),
            ("budget_state", "in", ("confirm", "validate", "done")),
            ("position_id.account_ids", "in", expense_account.ids),
            ("date_from", "<=", self.budget_date),
            ("date_to", ">=", self.budget_date),
        ])
        if not lines:
            return 0.0, 0.0, lines
        adjustments = self.env["dana.budget.adjustment"].sudo().search([
            ("status", "=", "approved"),
            ("department_id", "=", self.department_id.id),
            "|",
            ("source_account_id", "=", expense_account.id),
            ("target_account_id", "=", expense_account.id),
        ])
        budget_date = self.budget_date
        adjustment_in = sum(
            a.amount for a in adjustments
            if a.target_account_id == expense_account
            and a.target_date_from <= budget_date <= a.target_date_to)
        adjustment_out = sum(
            a.amount for a in adjustments
            if a.source_account_id == expense_account
            and a.source_date_from <= budget_date <= a.source_date_to)
        month_start = self.budget_date.replace(day=1)
        month_end = self.budget_date.replace(day=calendar.monthrange(self.budget_date.year, self.budget_date.month)[1])
        additional = sum(self.env["dana.additional.limit"].sudo().search([
            ("status", "=", "approved"),
            ("department_id", "=", self.department_id.id),
            ("expense_account_id", "=", expense_account.id),
            ("date", ">=", month_start),
            ("date", "<=", month_end),
        ]).mapped("amount"))
        planned = sum(lines.mapped("planned_amount")) + adjustment_in - adjustment_out + additional
        # Realized requests count at what was actually spent; open ones at what was requested.
        committed = sum(
            line.real_amount if line.request_id.realization_date else line.amount
            for line in self.env["dana.request.line"].sudo().search([
                ("request_id.department_id", "=", self.department_id.id),
                ("account_id", "=", expense_account.id),
                ("request_id.budget_date", ">=", min(lines.mapped("date_from"))),
                ("request_id.budget_date", "<=", max(lines.mapped("date_to"))),
                ("request_id.status", "not in", ("draft", "rejected", "cancelled")),
                ("request_id", "!=", self.id),
            ])
        )
        return planned, committed, lines

    def _format_money(self, amount):
        """Amount with the currency symbol and dot thousands separators, e.g. Rp 1.002.000.000."""
        self.ensure_one()
        currency = self.currency_id
        amount = currency.round(amount)
        # Whole amounts show no decimals; cents show only when the amount has them.
        places = 0 if amount == int(amount) else currency.decimal_places
        text = f"{abs(amount):,.{places}f}"
        text = text.replace(",", "#").replace(".", ",").replace("#", ".")
        sign = "-" if amount < 0 else ""
        return f"{sign}{currency.symbol} {text}"

    def _check_budget_accounts(self, account, requested_by_account):
        """Checks every account at once and reports all of them that are over budget, each with
        the amount it is over by."""
        self.ensure_one()
        over_budget = []
        for expense_account, requested in requested_by_account.items():
            planned, committed, lines = self._budget_position(account, expense_account)
            if not lines:
                raise UserError(
                    _(
                        "No budget covers %(department)s for account %(account)s on %(date)s.",
                        department=self.department_id.name,
                        account=expense_account.display_name,
                        date=self.budget_date,
                    )
                )
            over = self.currency_id.round(requested - (planned - committed))
            if over > 0:
                over_budget.append((expense_account, over))
        if over_budget:
            lines = "\n".join(
                "* %(account)s: %(over)s" % {
                    "account": expense_account.display_name,
                    "over": self._format_money(over),
                }
                for expense_account, over in over_budget
            )
            raise UserError(_("You are over budget. Please check this:\n\n%(lines)s", lines=lines))

    # ------------------------------------------------------------------
    # Approval hooks (called by om_approval when a stage is approved or refused)
    # ------------------------------------------------------------------

    def _on_approval_approved(self, request):
        stage = self.status
        if stage in STAGE_FIELDS:
            user_field, date_field = STAGE_FIELDS[stage]
            self.write({user_field: self.env.user.id, date_field: fields.Datetime.now()})
        if stage in ("waiting_leader", "waiting_division_head", "waiting_director"):
            self.message_post(body=_("Approved by %s.", self.env.user.name))
            self._advance_approval(after=stage)
        elif stage == "waiting_finance_manager":
            self.write({"status": "waiting_finance_process", "approval_state": "approved"})
            self.message_post(body=_("Approved by finance manager. Waiting for transfer."))
            self._schedule_activity(
                self.finance_staff_approver_id, _("Prepare transfer for %s", self.name)
            )
        elif stage == "waiting_leader_realization":
            self.write({
                "status": "waiting_finance_settlement",
                "approval_state": "approved",
                "code_voucher_lrd": self.env["ir.sequence"].next_by_code(
                    "dana.request.jv", sequence_date=fields.Date.context_today(self)
                ),
            })
            self.message_post(body=_("Receipts verified. Waiting for finance settlement."))
            self._schedule_activity(
                self.finance_staff_approver_id, _("Settle cash request %s", self.name)
            )

    def _on_approval_refused(self, request):
        refusal = request.line_ids.filtered(lambda line: line.state == "refused")[:1]
        reason = refusal.note or _("no reason given")
        if self.status == "waiting_leader_realization":
            # A refused realization goes back one step: the requester corrects it and submits again.
            self.write({
                "status": "waiting_user_realization",
                "approval_state": "refused",
                "rejection_reason": reason,
                "realization_date": False,
            })
            self.activity_ids.unlink()
            if self.requester_id:
                self._schedule_activity(
                    self.requester_id,
                    _("Realization of %s was refused, correct it and submit again", self.name),
                )
            self.message_post(body=_("Realization refused, back to the requester: %s", reason))
            return
        self.write({
            "status": "rejected",
            "approval_state": "refused",
            "rejection_reason": reason,
        })
        self.activity_ids.unlink()
        if self.requester_id:
            self._schedule_activity(
                self.requester_id, _("Request %s was rejected", self.name)
            )
        self.message_post(body=_("Rejected: %s", reason))

    def _on_approval_cancelled(self, request):
        # The approval was withdrawn by dana (reject or cancel); the status is set there.
        pass

    def _on_approval_reset(self):
        pass

    def action_approval_submit(self):
        raise UserError(_("Use the Submit button on the request."))

    # ------------------------------------------------------------------
    # Stage 4-5: disbursement
    # ------------------------------------------------------------------

    def _check_finance_process_date(self):
        self.ensure_one()
        if not self.processed_date:
            raise UserError(_("Fill in the processed date before processing %s.", self.name))

    def action_open_process_wizard(self):
        """Opens the popup asking whether the request needs realization."""
        self.ensure_one()
        self._check_group("dana.group_dana_finance_staff")
        self._ensure_status("waiting_finance_process")
        self._check_finance_process_date()
        return {
            "type": "ir.actions.act_window",
            "name": _("Process Payment"),
            "res_model": "dana.process.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_request_id": self.id},
        }

    def action_process_without_realization(self):
        """Finance pays and the request is done: no cash advance, no realization."""
        self.ensure_one()
        self._check_group("dana.group_dana_finance_staff")
        self._ensure_status("waiting_finance_process")
        self._check_finance_process_date()
        move = self._create_direct_payment_move()
        # Finance may read items but not write them; this step is limited to finance above.
        for line in self.line_ids.sudo():
            line.real_amount = line.amount
        self.write(
            {
                "status": "done",
                "finance_staff_user_id": self.env.user.id,
                "transfer_date": fields.Datetime.now(),
                "realization_date": self.processed_date,
                "advance_move_id": move.id,
            }
        )
        self.message_post(
            body=_("Paid without realization. Journal entry %(move)s posted.", move=move.name)
        )

    def _create_direct_payment_move(self):
        self.ensure_one()
        journal = self.journal_id
        bank_account = journal.default_account_id
        if not bank_account:
            raise UserError(
                _(
                    "Configure a default account on the cash/bank journal %(journal)s.",
                    journal=journal.display_name,
                )
            )
        by_account = {}
        for line in self.line_ids:
            by_account[line.account_id] = by_account.get(line.account_id, 0.0) + line.amount
        total = self.currency_id.round(sum(by_account.values()))
        move_lines = [
            fields.Command.create({
                "name": _("Payment for %s", self.name),
                "account_id": account.id,
                "debit": self.currency_id.round(amount),
                "credit": 0.0,
            })
            for account, amount in by_account.items()
        ]
        move_lines.append(fields.Command.create({
            "name": _("Payment for %s", self.name),
            "account_id": bank_account.id,
            "debit": 0.0,
            "credit": total,
        }))
        move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": journal.id,
            "date": self.processed_date,
            "ref": _("Payment %s", self.name),
            "company_id": self.company_id.id,
            "line_ids": move_lines,
        })
        move.action_post()
        return move

    def action_confirm_transfer(self):
        self.ensure_one()
        self._check_group("dana.group_dana_finance_staff")
        self._ensure_status("waiting_finance_process")
        self._check_finance_process_date()
        move = self._create_advance_move()
        self.write(
            {
                "status": "waiting_user_realization",
                "finance_staff_user_id": self.env.user.id,
                "transfer_date": fields.Datetime.now(),
                "advance_move_id": move.id,
            }
        )
        if self.requester_id:
            self._schedule_activity(
                self.requester_id,
                _("Upload receipts and submit realization for %s", self.name),
            )
        self.message_post(
            body=_("Cash advance disbursed. Journal entry %(move)s posted.", move=move.name)
        )

    def _create_advance_move(self):
        self.ensure_one()
        journal = self.journal_id
        bank_account = journal.default_account_id
        if not bank_account:
            raise UserError(
                _(
                    "Configure a default account on the cash/bank journal %(journal)s.",
                    journal=journal.display_name,
                )
            )
        if not self.advance_account_id:
            raise UserError(_("Configure the Employee Advance account first."))
        partner = self.requester_id.partner_id
        amount = self.currency_id.round(self.amount_requested)
        move = self.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": journal.id,
                "date": self.processed_date or fields.Date.context_today(self),
                "ref": _("Cash advance %s", self.name),
                "company_id": self.company_id.id,
                "partner_id": partner.id if partner else False,
                "line_ids": [
                    fields.Command.create(
                        {
                            "name": _("Advance to %s", self.requester_id.name),
                            "account_id": self.advance_account_id.id,
                            "debit": amount,
                            "credit": 0.0,
                            "partner_id": partner.id if partner else False,
                        }
                    ),
                    fields.Command.create(
                        {
                            "name": _("Cash advance %s", self.name),
                            "account_id": bank_account.id,
                            "debit": 0.0,
                            "credit": amount,
                        }
                    ),
                ],
            }
        )
        move.action_post()
        return move

    # ------------------------------------------------------------------
    # Stage 6-7: realization
    # ------------------------------------------------------------------

    def _compute_can_submit_realization(self):
        user = self.env.user
        for request in self:
            request.can_submit_realization = user in (request.requester_id, request.approver_leader_id)

    def action_submit_realization(self):
        self.ensure_one()
        self._check_group("dana.group_dana_user")
        if not self.can_submit_realization:
            raise UserError(_("Only the requester or their department head can submit the realization."))
        self._ensure_status("waiting_user_realization")
        if any(line.real_amount < 0 for line in self.line_ids):
            raise UserError(_("A realized amount cannot be negative."))
        if self.amount_realized and not self.receipt_attachment_ids:
            raise UserError(_("Attach at least one receipt before submitting."))
        if not self.realization_approver_id:
            raise UserError(
                _("No department head or division head is available to verify this realization.")
            )
        account = self.department_id.analytic_account_id
        realized_by_account = {}
        for line in self.line_ids:
            realized_by_account[line.account_id] = (
                realized_by_account.get(line.account_id, 0.0) + line.real_amount
            )
        if account:
            self._check_budget_accounts(
                account, {acc: amt for acc, amt in realized_by_account.items() if amt}
            )
        self.write({"realization_date": fields.Date.context_today(self)})
        self.message_post(
            body=_(
                "Realization submitted. Spent: %(spent)s, difference: %(diff)s.",
                spent=self._format_money(self.amount_realized),
                diff=self._format_money(self.amount_requested - self.amount_realized),
            )
        )
        self._start_stage("waiting_leader_realization", self.realization_approver_id)

    def action_close(self):
        self.ensure_one()
        self._check_group("dana.group_dana_finance_staff")
        self._ensure_status("waiting_finance_settlement")
        move = self._create_settlement_move()
        self.write(
            {
                "status": "done",
                "settlement_user_id": self.env.user.id,
                "settlement_date": fields.Datetime.now(),
                "settlement_move_id": move.id,
            }
        )
        self.activity_ids.unlink()
        self.message_post(
            body=_(
                "Settlement posted (%(move)s). Request closed.", move=move.name
            )
        )

    def _create_settlement_move(self):
        self.ensure_one()
        journal = self.journal_id
        bank_account = journal.default_account_id
        if not bank_account:
            raise UserError(
                _(
                    "Configure a default account on the cash/bank journal %(journal)s.",
                    journal=journal.display_name,
                )
            )
        partner = self.requester_id.partner_id
        requested = self.currency_id.round(sum(self.line_ids.mapped("amount")))
        realized = self.currency_id.round(sum(self.line_ids.mapped("real_amount")))
        variance = self.currency_id.round(requested - realized)
        lines = [
            fields.Command.create(
                {
                    "name": _("Expense settlement %(name)s: %(item)s", name=self.name, item=line.name),
                    "account_id": line.account_id.id,
                    "debit": self.currency_id.round(line.real_amount),
                    "credit": 0.0,
                    "partner_id": partner.id if partner else False,
                }
            )
            for line in self.line_ids.filtered(lambda line: line.real_amount)
        ] + [
            fields.Command.create(
                {
                    "name": _("Clear employee advance %s", self.name),
                    "account_id": self.advance_account_id.id,
                    "debit": 0.0,
                    "credit": requested,
                    "partner_id": partner.id if partner else False,
                }
            ),
        ]
        if variance > 0:
            lines.append(
                fields.Command.create(
                    {
                        "name": _("Refund of unused advance %s", self.name),
                        "account_id": bank_account.id,
                        "debit": variance,
                        "credit": 0.0,
                    }
                )
            )
        elif variance < 0:
            lines.append(
                fields.Command.create(
                    {
                        "name": _("Reimbursement to employee %s", self.name),
                        "account_id": bank_account.id,
                        "debit": 0.0,
                        "credit": -variance,
                    }
                )
            )
        move = self.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": journal.id,
                "date": fields.Date.context_today(self),
                "ref": _("Settlement %s", self.name),
                "company_id": self.company_id.id,
                "partner_id": partner.id if partner else False,
                "line_ids": lines,
            }
        )
        move.action_post()
        return move

    # ------------------------------------------------------------------
    # Rejection / reset / cancel
    # ------------------------------------------------------------------

    def action_reject(self):
        self.ensure_one()
        self._check_group(
            "dana.group_dana_user",
            "dana.group_dana_leader",
            "dana.group_dana_director",
            "dana.group_dana_finance_manager",
            "dana.group_dana_finance_staff",
        )
        if self.status in ("draft", "done", "rejected", "cancelled"):
            raise UserError(
                _("Request %(name)s cannot be rejected in status '%(status)s'.",
                  name=self.name, status=self._status_label())
            )
        if not self.rejection_reason:
            raise UserError(_("Please fill in the rejection reason."))
        self._cancel_open_approvals()
        self.write({"status": "rejected"})
        self.activity_ids.unlink()
        if self.requester_id:
            self._schedule_activity(
                self.requester_id, _("Request %s was rejected", self.name)
            )
        self.message_post(body=_("Rejected: %s", self.rejection_reason))

    def action_reset_draft(self):
        self.ensure_one()
        self._check_group("dana.group_dana_user")
        self._ensure_status("rejected", "cancelled")
        self.write({"status": "draft", "rejection_reason": False})
        self.activity_ids.unlink()
        self.message_post(body=_("Reset to draft."))


    # ------------------------------------------------------------------
    # Locking
    # ------------------------------------------------------------------

    def write(self, vals):
        if not self.env.su:
            if "requester_id" in vals:
                raise UserError(_("The requester of a request cannot be changed."))
            if "processed_date" in vals and not self._is_dana_finance_user():
                raise UserError(_("Only Finance can set the processed date."))
        for request in self:
            if request.status == "done":
                raise UserError(
                    _(
                        "Request %(name)s is done and can no longer be modified.",
                        name=request.name,
                    )
                )
        previous = {request.id: request.status for request in self} if "status" in vals else {}
        res = super().write(vals)
        if previous:
            self.env["dana.status.history"].sudo().create([
                {
                    "request_id": request.id,
                    "from_status": previous[request.id],
                    "to_status": request.status,
                }
                for request in self
                if previous[request.id] != request.status
            ])
        return res

    def unlink(self):
        for request in self:
            if request.status == "done":
                raise UserError(
                    _(
                        "Request %(name)s is done and can no longer be deleted.",
                        name=request.name,
                    )
                )
        return super().unlink()
