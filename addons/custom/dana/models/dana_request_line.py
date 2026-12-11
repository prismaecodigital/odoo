from odoo import api, fields, models


class DanaRequestLine(models.Model):
    """One item of a cash request: what it is for, on which expense account, and how much."""

    _name = "dana.request.line"
    _description = "Cash Request Item"
    _order = "sequence, id"
    _check_company_auto = True

    request_id = fields.Many2one("dana.request", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one(related="request_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="request_id.currency_id", readonly=True)
    name = fields.Char(string="Description", required=True)
    account_id = fields.Many2one(
        "account.account",
        string="Expense Account",
        required=True,
        check_company=True,
        default=lambda self: self.env["dana.request"]._default_account("expense"),
    )
    amount = fields.Monetary(required=True, currency_field="currency_id")
    real_amount = fields.Monetary(
        string="Realized",
        currency_field="currency_id",
        copy=False,
        help="The amount actually spent. Filled in during realization.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if "real_amount" not in vals and "amount" in vals:
                vals["real_amount"] = vals["amount"]
        return super().create(vals_list)
