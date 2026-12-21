from odoo import api, fields, models


class PkabSite(models.Model):
    _name = "pkab.site"
    _description = "PKAB Site"
    _order = "code"

    name = fields.Char(required=True)
    code = fields.Char(required=True)
    division_id = fields.Many2one(
        "hr.department", string="Division", required=True,
        domain="[('parent_id', '=', False)]", ondelete="restrict")
    analytic_account_id = fields.Many2one(
        "account.analytic.account", string="Cost Account",
        help="Where the cost of goods of this site is booked.")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company)

    _code_company_uniq = models.Constraint(
        "unique(code, company_id)", "The site code must be unique per company.")

    @api.depends("code", "name")
    def _compute_display_name(self):
        for site in self:
            site.display_name = f"[{site.code}] {site.name}" if site.code else site.name
