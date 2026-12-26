from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Stage -> label. Stages run in this order; 'rejected' can end a request before buying.
STAGES = [
    ("draft", "Draft"),
    ("leader", "Waiting for Department Head"),
    ("fpbd", "Purchasing Review"),
    ("funding", "Waiting for Funds"),
    ("buying", "Purchasing"),
    ("receiving", "Waiting for Goods Confirmation"),
    ("done", "Done"),
    ("rejected", "Rejected"),
]
OPEN_STAGES = ("draft", "leader", "fpbd", "funding", "buying", "receiving")
CLOSED_STAGES = ("done", "rejected")
ITEM_EDIT_STAGES = ("draft", "leader", "fpbd", "funding")
APPROVAL_FLOW_XMLID = "pkab.approval_flow_leader"
# Set by the application only: changing them directly would skip the approval steps.
SYSTEM_FIELDS = {"stage", "name", "request_type", "requester_id", "company_id", "approver_leader_id", "legacy_code"}
# Not editable once the request is closed.
CONTENT_FIELDS = {"department_id", "request_date", "description", "partner_id", "reject_reason", "line_ids"}
AUTO_COMPLETE_DAYS = 3


class PkabRequest(models.Model):
    _name = "pkab.request"
    _description = "PKAB Item Request"
    _inherit = ["approval.mixin"]
    _order = "id desc"
    _check_company_auto = True

    name = fields.Char(string="Number", default="/", readonly=True, copy=False, index=True, tracking=True)
    request_type = fields.Selection(
        [("item_request", "Items"), ("marketlist", "Marketlist")],
        string="Type", default="item_request", required=True, readonly=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, readonly=True)
    requester_id = fields.Many2one(
        "res.users", string="Requester", required=True, default=lambda self: self.env.user,
        readonly=True, copy=False, tracking=True)
    department_id = fields.Many2one(
        "hr.department", string="Department", required=True, tracking=True,
        check_company=True, default=lambda self: self.env.user.employee_id.department_id)
    division_id = fields.Many2one(
        "hr.department", string="Division", compute="_compute_division_id", store=True, readonly=True)
    request_date = fields.Date(string="Request Date", default=fields.Date.context_today, required=True,
                               readonly=True, copy=False)
    description = fields.Text(string="Purpose")
    stage = fields.Selection(
        STAGES, string="Stage", default="draft", required=True, tracking=True, index=True, copy=False)
    approver_leader_id = fields.Many2one(
        "res.users", string="Department Head (approver)", compute="_compute_approver_leader",
        store=True, readonly=True)
    partner_id = fields.Many2one(
        "res.partner", string="Vendor", tracking=True, check_company=True,
        help="Set by purchasing before the RFQ is created.")
    reject_reason = fields.Text(string="Reject Reason", copy=False)
    line_ids = fields.One2many("pkab.request.line", "request_id", string="Items", copy=True)
    history_ids = fields.One2many("pkab.status.history", "request_id", string="Stage History", readonly=True)
    can_edit_items = fields.Boolean(compute="_compute_can_edit_items")
    legacy_code = fields.Char(
        string="Legacy Number", readonly=True, copy=False, index=True,
        help="Number of the request in the former PKAB application.")
    purchase_order_ids = fields.Many2many(
        "purchase.order", string="RFQs / Orders", compute="_compute_purchase_order_ids", compute_sudo=True)

    _name_company_uniq = models.Constraint(
        "unique(name, company_id)", "The request number must be unique per company.")

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------

    @api.depends("department_id.parent_id")
    def _compute_division_id(self):
        for request in self:
            division = request.department_id
            while division.parent_id:
                division = division.parent_id
            request.division_id = division

    @api.depends("department_id", "department_id.manager_id", "department_id.parent_id")
    def _compute_approver_leader(self):
        for request in self:
            node = request.department_id
            leader = self.env["res.users"]
            while node and not leader:
                leader = node.manager_id.user_id
                node = node.parent_id
            request.approver_leader_id = leader

    @api.depends("stage")
    @api.depends_context("uid")
    def _compute_can_edit_items(self):
        """The requester writes the items of a draft; what was approved is changed by purchasing only."""
        purchasing = self.env.user.has_group("pkab.group_pkab_purchasing")
        for request in self:
            request.can_edit_items = request.stage == "draft" or (
                purchasing and request.stage in ITEM_EDIT_STAGES)

    @api.depends("line_ids.purchase_line_ids.order_id")
    def _compute_purchase_order_ids(self):
        for request in self:
            request.purchase_order_ids = request.line_ids.purchase_line_ids.order_id

    # ------------------------------------------------------------------
    # Create and history
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                department_id = vals.get("department_id") or self.env.user.employee_id.department_id.id
                department = self.env["hr.department"].browse(department_id)
                division = department
                while division.parent_id:
                    division = division.parent_id
                # The menus give the type as a default, so it is not always in the values.
                request_type = vals.get("request_type") or self.default_get(["request_type"])["request_type"]
                vals["name"] = division._pkab_next_name(request_type)
        requests = super().create(vals_list)
        if not self.env.su and any(request.stage != "draft" for request in requests):
            raise UserError(_("A new request starts as a draft."))
        for request in requests:
            request.env["pkab.status.history"].sudo().create({
                "request_id": request.id, "from_stage": False, "to_stage": request.stage})
        return requests

    def write(self, vals):
        if not self.env.su:
            if SYSTEM_FIELDS & set(vals):
                raise UserError(_("The stage, number, type and people of a request are set by its workflow."))
            for request in self:
                if request.stage in CLOSED_STAGES and CONTENT_FIELDS & set(vals):
                    raise UserError(_("%s is closed and can no longer be changed.", request.display_name))
                if "department_id" in vals and request.stage != "draft":
                    raise UserError(_("The department of %s can only be changed while it is a draft.",
                                      request.display_name))
        return super().write(vals)

    def _set_stage(self, stage, message=None):
        for request in self:
            old = request.stage
            request.sudo().write({"stage": stage})
            # The notices of the previous stage are settled; the ones users planned themselves stay.
            request.sudo().activity_ids.filtered("automated").unlink()
            request.env["pkab.status.history"].sudo().create({
                "request_id": request.id, "from_stage": old, "to_stage": stage})
            if message:
                request.message_post(body=message)

    def _notify(self, users, summary):
        """Activity for each user: the plan's next-actor notice."""
        for user in users:
            self.activity_schedule("mail.mail_activity_data_todo", user_id=user.id, summary=summary)

    def _purchasing_users(self):
        return self.env.ref("pkab.group_pkab_purchasing").sudo().user_ids

    def _ensure_stage(self, *stages):
        for request in self:
            if request.stage not in stages:
                raise UserError(_("%s is in stage '%s', which does not allow this step.",
                                  request.display_name, dict(STAGES)[request.stage]))

    def _ensure_purchasing(self):
        if not self.env.su and not self.env.user.has_group("pkab.group_pkab_purchasing"):
            raise UserError(_("Only purchasing can do this."))

    def _ensure_requester(self):
        for request in self:
            if self.env.user != request.requester_id and not self.env.user.has_group("pkab.group_pkab_manager"):
                raise UserError(_("Only the requester can do this on %s.", request.display_name))

    # ------------------------------------------------------------------
    # Stage 1: submit and department head approval (om_approval)
    # ------------------------------------------------------------------

    def action_submit(self):
        self._ensure_stage("draft")
        self._ensure_requester()
        for request in self:
            if not request.line_ids:
                raise UserError(_("Add at least one item before submitting %s.", request.display_name))
            if not request.name or request.name == "/":
                raise UserError(_("%s has no number yet.", request.display_name))
            if request.approver_leader_id and request.approver_leader_id != request.requester_id:
                request.sudo().approval_state = "to_approve"
                request._set_stage("leader", _("Submitted. Waiting for %s.", request.approver_leader_id.name))
                flow = request.env.ref(APPROVAL_FLOW_XMLID)
                request.env["approval.request"].with_user(request.requester_id)._request(request, flow)
            else:
                # Same person or no department head: skip the leader stage (dana rule R6)
                request._set_stage("fpbd", _("Submitted. No department head approval needed."))
                request._notify(request._purchasing_users(), _("Review PKAB %s", request.name))

    def _on_approval_approved(self, request):
        super()._on_approval_approved(request)
        self._set_stage("fpbd", _("Approved by %s.", self.env.user.name))
        self._notify(self._purchasing_users(), _("Review PKAB %s", self.name))

    def _on_approval_refused(self, request):
        super()._on_approval_refused(request)
        refusal = request.line_ids.filtered(lambda line: line.state == "refused")[:1]
        reason = refusal.note or _("no reason given")
        self.sudo().write({"reject_reason": reason})
        self._set_stage("rejected", _("Refused by %s: %s", self.env.user.name, reason))
        self._notify_rejected()

    def _notify_rejected(self):
        for request in self:
            request._notify(request.requester_id, _("%s was rejected: %s", request.name, request.reject_reason))

    def action_approval_refuse_leader(self):
        """Refuse dialog of the department head (om_approval opens the note)."""
        self._ensure_stage("leader")
        return self.action_approval_open_refuse()

    def action_approve_leader(self):
        self._ensure_stage("leader")
        self.action_approval_approve()
        return True

    # ------------------------------------------------------------------
    # Stage 2: purchasing review, funding, buying
    # ------------------------------------------------------------------

    def action_to_funding(self):
        """Purchasing tells the requester that the money is being waited for. It is a stage of its own:
        nothing skips it (plan decision 8)."""
        self._ensure_purchasing()
        self._ensure_stage("fpbd")
        for request in self:
            request._set_stage("funding", _("Waiting for funds. Purchasing will inform you."))
            request.activity_schedule(
                "mail.mail_activity_data_todo", user_id=request.requester_id.id,
                summary=_("Waiting for funds for %s", request.name))

    def action_to_buying(self):
        self._ensure_purchasing()
        self._ensure_stage("funding")
        for request in self:
            if not request.partner_id:
                raise UserError(_("Set the vendor on %s before buying.", request.display_name))
            request._set_stage("buying", _("Funds confirmed. Purchasing is buying the items."))

    def action_reject(self):
        """Purchasing rejects with the reason typed in the form."""
        self._ensure_purchasing()
        self._ensure_stage("fpbd", "funding")
        for request in self:
            if not (request.reject_reason or "").strip():
                raise UserError(_("Give a reason to reject %s.", request.display_name))
            request._set_stage("rejected", _("Rejected: %s", request.reject_reason))
            request._notify_rejected()

    # ------------------------------------------------------------------
    # Stage 3: RFQ / purchase orders
    # ------------------------------------------------------------------

    @api.model
    def _pkab_uom_root(self, uom):
        """Odoo 20 has no UoM categories: units of one family hang under the same reference unit."""
        while uom.relative_uom_id:
            uom = uom.relative_uom_id
        return uom

    def _pkab_non_stock_product(self, uom):
        """One generic non-storable product per UoM family: the RFQ line of a free-text item."""
        self.ensure_one()
        reference = self._pkab_uom_root(uom)
        code = f"PKAB-NS-{reference.id}"
        product = self.env["product.product"].sudo().search([("default_code", "=", code)], limit=1)
        if not product:
            template = self.env["product.template"].sudo().create({
                "name": _("PKAB non-stock item (%s)", reference.name),
                "default_code": code,
                "type": "consu",
                "is_storable": False,
                "uom_id": reference.id,
                "purchase_ok": True,
                "sale_ok": False,
            })
            product = template.product_variant_id
        return product

    def action_create_rfq(self):
        self._ensure_purchasing()
        self._ensure_stage("buying")
        for request in self:
            if not request.partner_id:
                raise UserError(_("Set the vendor on %s first.", request.display_name))
            lines = request.line_ids.filtered(lambda line: not line._pkab_active_purchase_lines())
            if not lines:
                raise UserError(_("All items of %s already have an RFQ.", request.display_name))
            warehouse = self.env["stock.warehouse"].search([("company_id", "=", request.company_id.id)], limit=1)
            if not warehouse:
                raise UserError(_("No warehouse exists for %s.", request.company_id.name))
            order = self.env["purchase.order"].create({
                "partner_id": request.partner_id.id,
                "company_id": request.company_id.id,
                "picking_type_id": warehouse.in_type_id.id,
                "origin": request.name,
                "receipt_reminder_email": False,  # PKAB sends its own notices
                "order_line": [(0, 0, request._pkab_rfq_line_vals(line)) for line in lines],
            })
            order.button_confirm()
            request.message_post(body=_("RFQ %s created and confirmed.", order.name))
        return True

    def _pkab_rfq_line_vals(self, line):
        product = line.product_id
        if product and self._pkab_uom_root(product.uom_id) != self._pkab_uom_root(line.uom_id):
            raise UserError(_("The unit '%s' of '%s' does not belong to the unit family of its product.",
                              line.uom_id.name, line.name))
        if not product:
            product = self._pkab_non_stock_product(line.uom_id)
        return {
            "product_id": product.id,
            "name": line.name + (f"\n{line.specifications}" if line.specifications else ""),
            "product_qty": line.product_qty,
            "uom_id": line.uom_id.id,
            "date_planned": fields.Datetime.to_datetime(line.date_required) or fields.Datetime.now(),
            "pkab_line_id": line.id,
            "price_unit": line.unit_price,
        }

    # ------------------------------------------------------------------
    # Stage 4: receiving (driven by stock pickings) and confirmation
    # ------------------------------------------------------------------

    @api.model
    def _pkab_sync_receipts(self, pickings):
        """Called after a picking is validated: a buying request with nothing left to receive moves on."""
        # The warehouse user who validates has no access to PKAB requests or purchase orders.
        lines = pickings.sudo().move_ids.purchase_line_id.pkab_line_id
        for request in lines.request_id:
            if request.stage != "buying":
                continue
            if any(line.qty_received > 0 for line in request.line_ids) and all(
                line._pkab_is_settled() for line in request.line_ids
            ):
                stage = request._pkab_after_receipt_stage()
                request._set_stage(stage, _("Items received."))
                if stage == "receiving":
                    request._notify(request.requester_id, _("Confirm receipt of %s", request.name))

    def _pkab_after_receipt_stage(self):
        """Stage once every item is received. Items wait for the requester's confirmation; marketlists
        close on the receipt itself (plan decision 10)."""
        self.ensure_one()
        return "receiving"

    def action_confirm_received(self):
        self._ensure_stage("receiving")
        self._ensure_requester()
        for request in self:
            request._set_stage("done", _("Receipt confirmed by %s.", self.env.user.name))

    def action_close_imported(self):
        """Close requests of the former application whose goods arrived before the change to Odoo. No receipt
        is made, so the stock is not counted a second time. Works on a selection in the list."""
        self._ensure_purchasing()
        for request in self:
            if not request.legacy_code:
                raise UserError(_("%s was not imported: close it with a receipt.", request.display_name))
            request._ensure_stage("buying")
            orders = request.sudo().line_ids.purchase_line_ids.order_id
            if orders.filtered(lambda order: order.state != "cancel"):
                raise UserError(_("%s has a purchase order: receive it or cancel it first.", request.display_name))
        for request in self:
            request._set_stage("done", _("Closed without a receipt in Odoo by %s.", self.env.user.name))
        return True

    @api.model
    def _cron_auto_complete(self):
        """Close the requests whose requester did not confirm the receipt in time."""
        limit = fields.Datetime.now() - timedelta(days=AUTO_COMPLETE_DAYS)
        for request in self.search([("stage", "=", "receiving")]):
            received = request.history_ids.filtered(lambda step: step.to_stage == "receiving").mapped("date")
            if received and max(received) <= limit:
                request._set_stage("done", _(
                    "Closed automatically: receipt not confirmed within %s days.", AUTO_COMPLETE_DAYS))
