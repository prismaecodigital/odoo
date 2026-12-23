from odoo import _, models


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    def _create_update_date_activity(self, updated_dates):
        """New receipt dates of the vendor: on PKAB orders a note in the chatter, not an activity. The PKAB
        notices are the only activities of the process."""
        if not self.order_line.pkab_line_id:
            return super()._create_update_date_activity(updated_dates)
        dates = ", ".join(
            f"{line.product_id.display_name}: {line.date_planned.date()} → {date.date()}"
            for line, date in updated_dates)
        self.message_post(body=_("%(vendor)s changed receipt dates: %(dates)s",
                                 vendor=self.partner_id.name, dates=dates))
        return self.env["mail.activity"]
