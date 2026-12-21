from odoo import fields, models


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    pkab_line_id = fields.Many2one(
        "pkab.request.line", string="PKAB Item", index=True, copy=False, ondelete="set null")
