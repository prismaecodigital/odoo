from odoo import _, fields, models


class DanaProcessWizard(models.TransientModel):
    """Popup shown when finance processes a request: does it need realization?"""

    _name = "dana.process.wizard"
    _description = "Process Cash Request"

    request_id = fields.Many2one("dana.request", required=True, readonly=True)
    needs_realization = fields.Boolean(
        string="Needs realization",
        default=True,
        help="Yes: a cash advance is paid and the requester realizes it later. "
        "No: the payment is final and the request is done.",
    )

    def action_confirm(self):
        self.ensure_one()
        if self.needs_realization:
            self.request_id.action_confirm_transfer()
        else:
            self.request_id.action_process_without_realization()
        return {"type": "ir.actions.act_window_close"}
