from odoo import _, api, fields, models
from odoo.exceptions import UserError

DANA_STATUS = [
    ("draft", "Draft"),
    ("waiting_leader", "Waiting for Leader"),
    ("waiting_director", "Waiting for Director"),
    ("waiting_finance_manager", "Waiting for Finance Manager"),
    ("waiting_finance_process", "Waiting for Finance Process"),
    ("waiting_user_realization", "Waiting for User Realization"),
    ("waiting_leader_realization", "Waiting for Leader"),
    ("waiting_finance_settlement", "Waiting for Finance"),
    ("done", "Done"),
    ("rejected", "Rejected"),
    ("cancelled", "Cancelled"),
]

REALIZED_STATUSES = (
    "waiting_leader_realization",
    "waiting_finance_settlement",
    "done",
)


class DanaRequest(models.Model):
    _name = "dana.request"
    _description = "Cash Outflow Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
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
    request_date = fields.Date(
        default=fields.Date.context_today,
        required=True,
        tracking=True,
    )
    purpose = fields.Text(required=True)

    amount_requested = fields.Monetary(
        currency_field="currency_id",
        required=True,
        tracking=True,
    )
    amount_realized = fields.Monetary(
        currency_field="currency_id",
        tracking=True,
        copy=False,
    )
    difference = fields.Monetary(
        compute="_compute_difference",
        store=True,
        currency_field="currency_id",
        readonly=True,
        help="Positive: refund due to the company. Negative: reimbursement due to the employee.",
    )
    director_required = fields.Boolean(
        related="company_id.dana_require_director",
        string="Director Approval Required",
        readonly=True,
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
    expense_account_id = fields.Many2one(
        "account.account",
        string="Expense Account",
        required=True,
        check_company=True,
        default=lambda self: self._default_account("expense"),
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

    leader_user_id = fields.Many2one(
        "res.users", string="Approved by Leader", readonly=True, copy=False, tracking=True
    )
    leader_approval_date = fields.Datetime(readonly=True, copy=False, tracking=True)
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
        return self.env["account.journal"].search(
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

    @api.depends("amount_requested", "amount_realized", "status")
    def _compute_difference(self):
        for request in self:
            if request.status in REALIZED_STATUSES:
                request.difference = request.currency_id.round(
                    request.amount_requested - request.amount_realized
                )
            else:
                request.difference = 0.0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("dana.request") or "/"
        return super().create(vals_list)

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

    def _get_leader_user(self):
        self.ensure_one()
        employee = (
            self.env["hr.employee"]
            .sudo()
            .search(
                [
                    ("user_id", "=", self.requester_id.id),
                    ("company_id", "=", self.company_id.id),
                ],
                limit=1,
            )
        )
        if not employee:
            raise UserError(_("The requester is not linked to an employee record."))
        leader_employee = employee.parent_id or employee.department_id.manager_id
        if not leader_employee or not leader_employee.user_id:
            raise UserError(
                _(
                    "No department head is linked to a user. Set the requester's manager "
                    "(or the department manager) with a linked user."
                )
            )
        return leader_employee.user_id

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

    # ------------------------------------------------------------------
    # Stage 1-3: request and approvals
    # ------------------------------------------------------------------

    def action_submit(self):
        self.ensure_one()
        self._check_group("dana.group_dana_user")
        self._ensure_status("draft")
        if not self.requester_id:
            raise UserError(_("Your user is not linked to an employee record."))
        if self.amount_requested <= 0:
            raise UserError(_("The requested amount must be greater than zero."))
        leader = self._get_leader_user()
        self.write({"status": "waiting_leader"})
        self._schedule_activity(leader, _("Approve cash request %s", self.name))
        self.message_post(body=_("Submitted for approval."))

    def action_approve_leader(self):
        self.ensure_one()
        self._check_group("dana.group_dana_leader")
        self._ensure_status("waiting_leader")
        self.write(
            {
                "leader_user_id": self.env.user.id,
                "leader_approval_date": fields.Datetime.now(),
            }
        )
        if self.director_required:
            director = self._get_director_user()
            self.write({"status": "waiting_director"})
            self._schedule_activity(
                director, _("Director approval required for %s", self.name)
            )
            self.message_post(body=_("Approved by department head. Waiting for director."))
        else:
            manager = self._get_finance_manager_user()
            self.write({"status": "waiting_finance_manager"})
            self._schedule_activity(
                manager, _("Finance manager approval for %s", self.name)
            )
            self.message_post(
                body=_(
                    "Approved by department head. Director approval is disabled, "
                    "forwarded to finance manager."
                )
            )

    def action_approve_director(self):
        self.ensure_one()
        self._check_group("dana.group_dana_director")
        self._ensure_status("waiting_director")
        self.write(
            {
                "director_user_id": self.env.user.id,
                "director_approval_date": fields.Datetime.now(),
            }
        )
        manager = self._get_finance_manager_user()
        self.write({"status": "waiting_finance_manager"})
        self._schedule_activity(manager, _("Finance manager approval for %s", self.name))
        self.message_post(body=_("Approved by director. Waiting for finance manager."))

    def action_approve_finance_manager(self):
        self.ensure_one()
        self._check_group("dana.group_dana_finance_manager")
        self._ensure_status("waiting_finance_manager")
        self.write(
            {
                "finance_manager_user_id": self.env.user.id,
                "finance_manager_approval_date": fields.Datetime.now(),
            }
        )
        staff = self._get_finance_staff_user()
        self.write({"status": "waiting_finance_process"})
        self._schedule_activity(staff, _("Prepare transfer for %s", self.name))
        self.message_post(body=_("Approved by finance manager. Waiting for transfer."))

    # ------------------------------------------------------------------
    # Stage 4-5: disbursement
    # ------------------------------------------------------------------

    def action_confirm_transfer(self):
        self.ensure_one()
        self._check_group("dana.group_dana_finance_staff")
        self._ensure_status("waiting_finance_process")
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
                "date": fields.Date.context_today(self),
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

    def action_submit_realization(self):
        self.ensure_one()
        self._check_group("dana.group_dana_user")
        self._ensure_status("waiting_user_realization")
        if self.amount_realized < 0:
            raise UserError(_("The realized amount cannot be negative."))
        if not self.receipt_attachment_ids:
            raise UserError(_("Attach at least one receipt before submitting."))
        leader = self._get_leader_user()
        self.write(
            {
                "status": "waiting_leader_realization",
                "realization_date": fields.Date.context_today(self),
            }
        )
        self._schedule_activity(leader, _("Verify receipts for %s", self.name))
        self.message_post(
            body=_(
                "Realization submitted. Spent: %(spent).2f, difference: %(diff).2f.",
                spent=self.amount_realized,
                diff=self.currency_id.round(
                    self.amount_requested - self.amount_realized
                ),
            )
        )

    def action_approve_realization(self):
        self.ensure_one()
        self._check_group("dana.group_dana_leader")
        self._ensure_status("waiting_leader_realization")
        self.write(
            {
                "realization_leader_user_id": self.env.user.id,
                "realization_leader_approval_date": fields.Datetime.now(),
            }
        )
        staff = self._get_finance_staff_user()
        self.write({"status": "waiting_finance_settlement"})
        self._schedule_activity(staff, _("Settle cash request %s", self.name))
        self.message_post(body=_("Receipts verified. Waiting for finance settlement."))

    # ------------------------------------------------------------------
    # Stage 8-9: settlement and closing
    # ------------------------------------------------------------------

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
        requested = self.currency_id.round(self.amount_requested)
        realized = self.currency_id.round(self.amount_realized)
        variance = self.currency_id.round(requested - realized)
        lines = [
            fields.Command.create(
                {
                    "name": _("Expense settlement %s", self.name),
                    "account_id": self.expense_account_id.id,
                    "debit": realized,
                    "credit": 0.0,
                    "partner_id": partner.id if partner else False,
                }
            ),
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

    def action_cancel(self):
        self.ensure_one()
        self._check_group("dana.group_dana_user")
        self._ensure_status("draft", "rejected")
        self.write({"status": "cancelled"})
        self.activity_ids.unlink()
        self.message_post(body=_("Cancelled."))

    # ------------------------------------------------------------------
    # Locking
    # ------------------------------------------------------------------

    def write(self, vals):
        for request in self:
            if request.status == "done":
                raise UserError(
                    _(
                        "Request %(name)s is done and can no longer be modified.",
                        name=request.name,
                    )
                )
        return super().write(vals)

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
