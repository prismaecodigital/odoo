from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    dana_require_director = fields.Boolean(
        string="Require Director Approval",
        default=False,
        help="When enabled, every request waits for director approval after the "
        "department head. When disabled, the director step is skipped.",
    )
    dana_director_user_id = fields.Many2one(
        "res.users",
        string="Default Director",
        help="Fallback director when no user belongs to the Dana / Director group.",
    )
    dana_finance_manager_user_id = fields.Many2one(
        "res.users",
        string="Default Finance Manager",
        help="Fallback finance manager when no user belongs to the Dana / Finance Manager group.",
    )
    dana_finance_staff_user_id = fields.Many2one(
        "res.users",
        string="Default Finance Staff",
        help="Fallback finance staff when no user belongs to the Dana / Finance Staff group.",
    )
    dana_advance_account_id = fields.Many2one(
        "account.account",
        string="Employee Advance Account",
        check_company=True,
        domain="[('account_type', '=', 'asset_current')]",
        help="Debited when the cash advance is disbursed.",
    )
    dana_expense_account_id = fields.Many2one(
        "account.account",
        string="Default Expense Account",
        check_company=True,
        domain="[('account_type', 'in', ('expense', 'expense_direct_cost'))]",
        help="Debited when the realization is settled.",
    )
    dana_journal_id = fields.Many2one(
        "account.journal",
        string="Cash/Bank Journal",
        check_company=True,
        domain="[('type', 'in', ('bank', 'cash'))]",
        help="Journal used for the cash advance and the settlement variance.",
    )
