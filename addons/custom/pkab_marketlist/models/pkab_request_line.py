from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PkabRequestLine(models.Model):
    _inherit = "pkab.request.line"

    issue_move_ids = fields.One2many("stock.move", "pkab_line_id", string="Issues to Divisions")
    issued_qty = fields.Float(
        string="Issued", digits="Product Unit", compute="_compute_issued_qty", compute_sudo=True)
    to_issue_qty = fields.Float(
        string="To Issue", digits="Product Unit", compute="_compute_issued_qty", compute_sudo=True)

    @api.depends("issue_move_ids.state", "issue_move_ids.product_uom_qty", "qty_received")
    def _compute_issued_qty(self):
        for line in self:
            issued = sum(move.product_uom_qty for move in line.issue_move_ids
                         if move.state != "cancel")
            line.issued_qty = issued
            line.to_issue_qty = max(line.qty_received - issued, 0.0)

    @api.onchange("product_id")
    def _onchange_marketlist_product(self):
        """The product names the marketlist item and sets its unit."""
        if self.request_id.request_type == "marketlist" and self.product_id:
            self.name = self.product_id.display_name
            self.uom_id = self.product_id.uom_id

    @api.constrains("product_id", "request_id")
    def _check_marketlist_product(self):
        for line in self:
            if line.request_id.request_type == "marketlist" and not line.product_id.is_storable:
                raise ValidationError(_("Every marketlist line needs a stock product (%s).", line.name))
