from odoo import fields, models


class StockMove(models.Model):
    _inherit = "stock.move"

    pkab_line_id = fields.Many2one(
        "pkab.request.line", string="PKAB Item", index=True, copy=False, ondelete="set null")

    def _pkab_is_division_issue(self):
        self.ensure_one()
        return bool(
            self.location_dest_id.pkab_division_id
            and self.product_id.is_storable
            and self.product_id.valuation == "real_time"
            and not self.uom_id.is_zero(self.quantity)
        )

    def _should_create_account_move(self):
        # A division location has no valuation account of its own: the COGS is booked on the
        # product's expense account, so the issue still gets its journal entry.
        return super()._should_create_account_move() or self._pkab_is_division_issue()

    def _get_account_move_line_vals(self):
        vals_list = super()._get_account_move_line_vals()
        if not self._pkab_is_division_issue():
            return vals_list
        cogs = self.product_id._get_product_accounts()["expense"]
        for vals in vals_list:
            if not vals.get("account_id"):
                vals["account_id"] = cogs.id
        return vals_list

    def _get_analytic_distribution(self):
        """Items leaving for a division carry its analytic account, so their COGS lands on the division."""
        res = super()._get_analytic_distribution()
        division = self.location_dest_id.pkab_division_id
        if division and division.analytic_account_id:
            res = dict(res or {}, **{str(division.analytic_account_id.id): 100})
        return res
