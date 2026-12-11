from odoo import fields, models

from .dana_request import DANA_STATUS


class DanaStatusHistory(models.Model):
    """One row per status change of a cash request, for the History tab."""

    _name = "dana.status.history"
    _description = "Cash Request Status History"
    _order = "id desc"

    request_id = fields.Many2one("dana.request", required=True, ondelete="cascade", index=True)
    from_status = fields.Selection(DANA_STATUS, readonly=True)
    to_status = fields.Selection(DANA_STATUS, required=True, readonly=True)
    user_id = fields.Many2one("res.users", default=lambda self: self.env.user, readonly=True)
    date = fields.Datetime(default=fields.Datetime.now, readonly=True)
