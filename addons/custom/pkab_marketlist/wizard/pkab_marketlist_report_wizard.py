from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class PkabMarketlistReportWizard(models.TransientModel):
    _name = "pkab.marketlist.report.wizard"
    _description = "Marketlist Report Wizard"

    date_from = fields.Date(
        string="From", required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(string="To", required=True, default=fields.Date.context_today)
    division_ids = fields.Many2many(
        "hr.department", string="Divisions", help="Leave empty for all divisions.")

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from > wizard.date_to:
                raise ValidationError(_("The start date must be before the end date."))

    def _get_requests(self):
        """Marketlists in the period and divisions chosen. Rejected marketlists are left out."""
        self.ensure_one()
        domain = [
            ("request_type", "=", "marketlist"),
            ("stage", "!=", "rejected"),
            ("request_date", ">=", self.date_from),
            ("request_date", "<=", self.date_to),
        ]
        if self.division_ids:
            domain.append(("division_id", "in", self.division_ids.ids))
        return self.env["pkab.request"].search(domain, order="division_id, request_date, name")

    def action_print(self):
        self.ensure_one()
        requests = self._get_requests()
        if not requests:
            raise UserError(_("No marketlists match these filters."))
        return self.env.ref("pkab_marketlist.action_report_marketlist").report_action(requests)
