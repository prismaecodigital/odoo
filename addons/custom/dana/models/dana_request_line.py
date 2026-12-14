from odoo import _, api, fields, models
from odoo.exceptions import UserError


class DanaRequestLine(models.Model):
    """One item of a cash request: what it is for, on which expense account, and how much."""

    _name = "dana.request.line"
    _description = "Cash Request Item"
    _order = "sequence, id"
    _check_company_auto = True

    budget_planned = fields.Monetary(
        string="Budget Planned", compute="_compute_budget", currency_field="currency_id")
    budget_available = fields.Monetary(
        string="Budget Left", compute="_compute_budget", currency_field="currency_id")

    request_id = fields.Many2one("dana.request", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one(related="request_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="request_id.currency_id", readonly=True)
    name = fields.Char(string="Description", required=True)
    account_id = fields.Many2one(
        "account.account",
        string="Expense Account",
        required=True,
        index=True,
        check_company=True,
        default=lambda self: self.env["dana.request"]._default_account("expense"),
    )
    allowed_account_ids = fields.Many2many(
        "account.account",
        compute="_compute_allowed_account_ids",
        string="Allowed Accounts",
        help="Expense accounts budgeted for the requester's department on the request's budget date.",
    )
    amount = fields.Monetary(required=True, currency_field="currency_id")
    real_amount = fields.Monetary(
        string="Realized",
        currency_field="currency_id",
        copy=False,
        help="The amount actually spent. Filled in during realization.",
    )

    @api.depends("request_id.department_id", "request_id.budget_date")
    def _compute_allowed_account_ids(self):
        """Only COAs budgeted for the department can be picked for an item."""
        for line in self:
            request = line.request_id
            account = request.department_id.analytic_account_id
            accounts = self.env["account.account"]
            if account and request.budget_date:
                budget_lines = self.env["account.budget.line"].sudo().search([
                    ("analytic_account_id", "=", account.id),
                    ("budget_state", "in", ("confirm", "validate", "done")),
                    ("date_from", "<=", request.budget_date),
                    ("date_to", ">=", request.budget_date),
                ])
                accounts = budget_lines.mapped("position_id.account_ids")
            line.allowed_account_ids = accounts

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if "amount" not in vals and "request_id" in vals:
                # An item added while realizing was not requested: it starts at zero.
                if self.env["dana.request"].browse(vals["request_id"]).status == "waiting_user_realization":
                    vals["amount"] = 0.0
            if "real_amount" not in vals and "amount" in vals:
                vals["real_amount"] = vals["amount"]
        for vals in vals_list:
            request = self.env["dana.request"].browse(vals.get("request_id"))
            if request.exists() and request.status not in ("draft", "waiting_user_realization"):
                raise UserError(
                    _("Items of request %(name)s can no longer be added in status '%(status)s'.",
                      name=request.name, status=request.status)
                )
        return super().create(vals_list)

    @api.depends("request_id.department_id", "request_id.budget_date", "account_id", "amount",
                 "request_id.line_ids.amount", "request_id.line_ids.account_id")
    def _compute_budget(self):
        """Planned budget for this item's account and what is still left after other requests and
        the other items of this request on the same account. Shown for information; the submit
        check enforces the same numbers."""
        for line in self:
            request = line.request_id
            account = request.department_id.analytic_account_id
            if not account or not line.account_id or not request.budget_date:
                line.budget_planned = 0.0
                line.budget_available = 0.0
                continue
            planned, committed, _lines = request._budget_position(account, line.account_id)
            same_account = sum(
                item.amount for item in request.line_ids if item.account_id == line.account_id
            )
            line.budget_planned = planned
            line.budget_available = planned - committed - same_account

    def _check_editable(self, fields_changed=None):
        """Items are fixed once the request leaves draft. During realization the requester may
        change the realized amount, the description, the account and the order, and may add or
        remove items; the requested amount stays fixed."""
        for line in self:
            status = line.request_id.status
            if status == "draft":
                continue
            if status == "waiting_user_realization" and (
                    fields_changed is None or fields_changed <= {"real_amount", "name", "account_id", "sequence"}):
                continue
            if (status == "waiting_finance_process" and fields_changed is not None
                    and fields_changed <= {"real_amount"}):
                continue  # finance pays without realization and records the realized amounts
            raise UserError(
                _("Items of request %(name)s can no longer be changed in status '%(status)s'.",
                  name=line.request_id.name, status=line.request_id.status)
            )

    def write(self, vals):
        self._check_editable(set(vals))
        return super().write(vals)

    def unlink(self):
        self._check_editable()
        for request in self.mapped("request_id"):
            if request.status == "waiting_user_realization" and not request.line_ids - self:
                raise UserError(_("Keep at least one item in request %s to realize.", request.name))
        return super().unlink()
