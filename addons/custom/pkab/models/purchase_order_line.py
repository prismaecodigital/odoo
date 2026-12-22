from odoo import _, fields, models
from odoo.exceptions import UserError


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    pkab_line_id = fields.Many2one(
        "pkab.request.line", string="PKAB Item", index=True, copy=False, ondelete="set null")

    def _pkab_bill_vals(self):
        """Asset or expense of the vendor bill line, decided by the PKAB accounting treatment."""
        self.ensure_one()
        if not self.pkab_line_id or not self.product_id:
            return {}
        treatment = self.pkab_line_id.accounting_treatment
        product = self.product_id.with_company(self.company_id)
        category = product.asset_category_id
        if treatment == "asset":
            if not category:
                raise UserError(_("'%s' has no asset type, so it cannot be booked as an asset.",
                                  product.display_name))
            return {"asset_category_id": category.id, "account_id": category.account_asset_id.id}
        if treatment == "expense":
            return {"asset_category_id": False,
                    "account_id": product._get_product_accounts()["expense"].id}
        if category:
            # product setting: the product's asset type decides
            return {"asset_category_id": category.id, "account_id": category.account_asset_id.id}
        return {}

    def _prepare_account_move_line(self, move=False):
        res = super()._prepare_account_move_line(move=move)
        res.update(self._pkab_bill_vals())
        return res
