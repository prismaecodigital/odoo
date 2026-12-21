from odoo import models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def button_validate(self):
        # Covers the normal validation and the barcode app (om_stock_barcode calls button_validate too).
        res = super().button_validate()
        self.env["pkab.request"].sudo()._pkab_sync_receipts(self)
        return res
