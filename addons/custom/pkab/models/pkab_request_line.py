from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PkabRequestLine(models.Model):
    _name = "pkab.request.line"
    _description = "PKAB Request Line"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    request_id = fields.Many2one("pkab.request", required=True, index=True, ondelete="cascade")
    company_id = fields.Many2one(related="request_id.company_id", store=True)
    state = fields.Selection(related="request_id.stage", store=False)
    name = fields.Char(string="Item", required=True)
    specifications = fields.Text(string="Specifications")
    brand = fields.Char(string="Brand")
    product_qty = fields.Float(string="Quantity", digits="Product Unit", required=True, default=1.0)
    uom_id = fields.Many2one("uom.uom", string="Unit", required=True)
    date_required = fields.Date(string="Required Date")
    product_id = fields.Many2one(
        "product.product", string="Product",
        help="Empty for free-text items. Purchasing may pick a stock product before the RFQ.")
    unit_price = fields.Float(
        string="Unit Price", digits="Product Price",
        help="Vendor price per unit, entered by purchasing before the RFQ. It values the stock and the asset.")
    accounting_treatment = fields.Selection(
        [("product", "Product setting"), ("expense", "Expense"), ("asset", "Asset")],
        string="Accounting Treatment", default="product", required=True,
        help="Product setting: an asset when the product has an asset type, else an expense. "
        "Only the accounting manager can change it.")
    purchase_line_ids = fields.One2many("purchase.order.line", "pkab_line_id", string="RFQ Lines")
    qty_received = fields.Float(
        string="Received", digits="Product Unit", compute="_compute_qty_received", store=True, compute_sudo=True)

    legacy_quantity = fields.Char(
        string="Legacy Quantity", readonly=True, copy=False,
        help="Quantity and unit as typed in the former PKAB application.")
    legacy_received_qty = fields.Float(
        string="Legacy Received", digits="Product Unit", readonly=True, copy=False)
    legacy_received_date = fields.Date(string="Legacy Received On", readonly=True, copy=False)

    @api.depends("purchase_line_ids.qty_received", "purchase_line_ids.product_qty")
    def _compute_qty_received(self):
        for line in self:
            line.qty_received = sum(line.purchase_line_ids.mapped("qty_received"))

    @api.constrains("product_qty")
    def _check_product_qty(self):
        for line in self:
            if line.product_qty <= 0:
                raise UserError(_("The quantity of '%s' must be positive.", line.name))

    def _check_editable(self):
        for line in self:
            if line.request_id.stage not in ("draft", "leader", "fpbd", "funding"):
                raise UserError(_("The items of %s can no longer be changed.", line.request_id.display_name))

    def _check_treatment_access(self, vals):
        if "accounting_treatment" in vals and not self.env.user.has_group("account.group_account_manager"):
            raise UserError(_("Only the accounting manager can change the accounting treatment."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("accounting_treatment", "product") != "product":
                self._check_treatment_access(vals)
        lines = super().create(vals_list)
        lines._check_editable()
        return lines

    def write(self, vals):
        self._check_treatment_access(vals)
        self._check_editable()
        return super().write(vals)

    def unlink(self):
        self._check_editable()
        return super().unlink()
