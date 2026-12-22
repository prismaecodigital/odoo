from odoo import models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _inverse_product_id(self):
        # The product's asset type is copied onto the line when the product is set; a PKAB line keeps the
        # accounting treatment chosen on the request instead.
        res = super()._inverse_product_id()
        for line in self.filtered(lambda l: l.purchase_line_id.pkab_line_id):
            vals = line.purchase_line_id._pkab_bill_vals()
            if vals:
                line.write(vals)
        return res
