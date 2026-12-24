from datetime import timedelta

from dateutil.relativedelta import relativedelta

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
        "ir.sequence", string="PKAB Item Sequence", copy=False, readonly=True)
    pkab_marketlist_sequence_id = fields.Many2one(
        "ir.sequence", string="PKAB Marketlist Sequence", copy=False, readonly=True)

    _pkab_code_uniq = models.Constraint("unique(pkab_code)", "The PKAB code must be unique.")

    @api.model_create_multi
    def create(self, vals_list):
        departments = super().create(vals_list)
        for department in departments.filtered(lambda d: d.pkab_code and not d.parent_id):
            department._pkab_ensure_sequences()
        return departments

    def write(self, vals):
        res = super().write(vals)
        if "pkab_code" in vals:
            for department in self.filtered(lambda d: d.pkab_code and not d.parent_id):
                department._pkab_ensure_sequences()
        return res

    def _pkab_ensure_sequences(self):
        self.ensure_one()
        self._pkab_sequence_for_field("pkab_sequence_id", f"{self.pkab_code}/%(y)s%(month)s/",
                                      _("PKAB Item %s", self.pkab_code))
        self._pkab_sequence_for_field("pkab_marketlist_sequence_id",
                                      f"{self.pkab_code}/ML/%(y)s%(month)s/",
                                      _("PKAB Marketlist %s", self.pkab_code))

    def _pkab_sequence_for_field(self, field, prefix, name):
        self.ensure_one()
        sequence = self[field]
        if sequence:
            sequence.sudo().prefix = prefix
            return sequence
        sequence = self.env["ir.sequence"].sudo().create({
            "name": name,
            "code": f"pkab.{field}.{self.id}",
            "prefix": prefix,
            "padding": 3,
            "use_date_range": True,
        })
        self.sudo()[field] = sequence
        return sequence

    def _pkab_next_name(self, request_type=None):
        """Next number of a division for an item request or a marketlist."""
        self.ensure_one()
        field = "pkab_marketlist_sequence_id" if request_type == "marketlist" else "pkab_sequence_id"
        if not self[field]:
            if not self.pkab_code:
                raise UserError(_("Set a PKAB code on the division '%s' first.", self.display_name))
            self._pkab_ensure_sequences()
        today = fields.Date.context_today(self)
        self._pkab_ensure_month_range(self[field], today)
        return self[field].next_by_id(sequence_date=today)

    def _pkab_ensure_month_range(self, sequence, day):
        """Odoo opens yearly date ranges on its own; the PKAB counter restarts every month."""
        Range = self.env["ir.sequence.date_range"].sudo()
        first = day.replace(day=1)
        last = first + relativedelta(months=1, days=-1)
        current = Range.search([
            ("sequence_id", "=", sequence.id), ("date_from", "<=", day), ("date_to", ">=", day)], limit=1)
        if current and current.date_from >= first and current.date_to <= last:
            return current
        number = 1
        if current:
            # A yearly range from before: close it, and continue its counter for the running month only.
            number = current.number_next_actual
            if current.date_from < first:
                current.date_to = first - timedelta(days=1)
            else:
                current.date_to = last
                return current
        # number_next is ignored on creation; number_next_actual sets the counter
        return Range.create({
            "sequence_id": sequence.id, "date_from": first, "date_to": last, "number_next_actual": number})
