from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrDepartment(models.Model):
    _inherit = "hr.department"

    pkab_code = fields.Char(
        string="PKAB Code",
        help="Division code used in request numbers, e.g. RSS gives RSS/2612/001. "
        "Set it on top-level divisions only.",
    )
    pkab_sequence_id = fields.Many2one(
        "ir.sequence", string="PKAB Request Sequence", copy=False, readonly=True)

    _pkab_code_uniq = models.Constraint("unique(pkab_code)", "The PKAB code must be unique.")

    @api.model_create_multi
    def create(self, vals_list):
        departments = super().create(vals_list)
        for department in departments.filtered(lambda d: d.pkab_code and not d.parent_id):
            department._pkab_ensure_sequence()
        return departments

    def write(self, vals):
        res = super().write(vals)
        if "pkab_code" in vals:
            for department in self.filtered(lambda d: d.pkab_code and not d.parent_id):
                department._pkab_ensure_sequence()
        return res

    def _pkab_ensure_sequence(self):
        self.ensure_one()
        if self.pkab_sequence_id:
            self.pkab_sequence_id.sudo().prefix = f"{self.pkab_code}/%(y)s%(month)s/"
            return
        self.sudo().pkab_sequence_id = self.env["ir.sequence"].sudo().create({
            "name": _("PKAB Request %s", self.pkab_code),
            "code": f"pkab.request.{self.id}",
            "prefix": f"{self.pkab_code}/%(y)s%(month)s/",
            "padding": 3,
            "use_date_range": True,
        })

    def _pkab_next_name(self):
        self.ensure_one()
        if not self.pkab_sequence_id:
            raise UserError(_("Set a PKAB code on the division '%s' first.", self.display_name))
        return self.pkab_sequence_id.next_by_id()
