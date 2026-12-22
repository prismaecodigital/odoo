from odoo import fields, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    pkab_division_id = fields.Many2one("hr.department", string="PKAB Division", index=True, copy=False)
