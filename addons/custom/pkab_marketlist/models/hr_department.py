from odoo import _, models
from odoo.exceptions import UserError


class HrDepartment(models.Model):
    _inherit = "hr.department"

    def _pkab_issue_location(self):
        """The location a division receives marketlist items at: a customer-type location, so that the
        cost of the items leaving for it is booked as COGS on the division's analytic account."""
        self.ensure_one()
        if not self.analytic_account_id:
            raise UserError(_("The division '%s' has no analytic account yet.", self.display_name))
        Location = self.env["stock.location"].sudo()
        location = Location.search([("pkab_division_id", "=", self.id)], limit=1)
        if not location:
            warehouse = self.env["stock.warehouse"].sudo().search(
                [("company_id", "=", self.company_id.id)], limit=1)
            if not warehouse:
                raise UserError(_("No warehouse exists for %s.", self.company_id.name))
            location = Location.create({
                "name": _("Division %s", self.name),
                "usage": "customer",
                "location_id": warehouse.view_location_id.id,
                "company_id": self.company_id.id,
                "pkab_division_id": self.id,
            })
        return location
