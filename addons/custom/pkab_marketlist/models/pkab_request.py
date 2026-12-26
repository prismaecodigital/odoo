from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PkabRequest(models.Model):
    _inherit = "pkab.request"

    is_purchasing_user = fields.Boolean(compute="_compute_is_purchasing_user")

    @api.depends_context("uid")
    def _compute_is_purchasing_user(self):
        self.is_purchasing_user = self.env.user.has_group("pkab.group_pkab_purchasing")

    def _ml(self):
        return self.filtered(lambda request: request.request_type == "marketlist")

    def action_submit(self):
        """Marketlists have no department head stage: purchasing reviews them straight away."""
        marketlists = self._ml()
        items = self - marketlists
        if items:
            super(PkabRequest, items).action_submit()
        for request in marketlists:
            request._ensure_stage("draft")
            request._ensure_requester()
            if not request.line_ids:
                raise UserError(_("Add at least one product before submitting %s.", request.display_name))
            request._set_stage("fpbd", _("Submitted to purchasing."))
            request._notify(request._purchasing_users(), _("Review marketlist %s", request.name))
        return True

    def action_to_funding(self):
        if self._ml():
            raise UserError(_("Marketlists have no funding stage. Set the vendor and create the RFQ."))
        return super().action_to_funding()

    def action_to_buying(self):
        """Marketlists go from purchasing review to buying; items keep the purchasing check."""
        self._ensure_purchasing()
        items = self - self._ml()
        marketlists = self._ml()
        if items:
            super(PkabRequest, items).action_to_buying()
        for request in marketlists:
            request._ensure_stage("fpbd")
            if not request.partner_id:
                raise UserError(_("Set the vendor on %s before buying.", request.display_name))
            request._set_stage("buying", _("Purchasing is buying the marketlist."))
        return True

    def _pkab_after_receipt_stage(self):
        self.ensure_one()
        if self.request_type == "marketlist":
            return "done"
        return super()._pkab_after_receipt_stage()

    def action_issue_to_division(self):
        """Issue what was received to the division: an outgoing transfer, costed as COGS on the division."""
        self._ensure_purchasing()
        for request in self:
            request._ensure_stage("buying", "done")
            if request.request_type != "marketlist":
                raise UserError(_("Only marketlists are issued to divisions."))
            warehouse = self.env["stock.warehouse"].search([("company_id", "=", request.company_id.id)], limit=1)
            if not warehouse:
                raise UserError(_("No warehouse exists for %s.", request.company_id.name))
            lines = request.line_ids.filtered(lambda line: line.to_issue_qty > 0)
            if not lines:
                raise UserError(_("Nothing received is left to issue on %s.", request.display_name))
            location = request.division_id._pkab_issue_location()
            picking = self.env["stock.picking"].create({
                "picking_type_id": warehouse.out_type_id.id,
                "location_id": warehouse.lot_stock_id.id,
                "location_dest_id": location.id,
                "origin": request.name,
                "move_ids": [(0, 0, {
                    "product_id": line.product_id.id,
                    "product_uom_qty": line.to_issue_qty,
                    "location_id": warehouse.lot_stock_id.id,
                    "location_dest_id": location.id,
                    "pkab_line_id": line.id,
                }) for line in lines],
            })
            picking.action_confirm()
            request.message_post(body=_("Issue %s created for %s.", picking.name, request.division_id.name))
        return True
