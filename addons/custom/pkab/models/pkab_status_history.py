from odoo import fields, models


class PkabStatusHistory(models.Model):
    _name = "pkab.status.history"
    _description = "PKAB Stage History"
    _order = "id"

    request_id = fields.Many2one("pkab.request", required=True, index=True, ondelete="cascade")
    from_stage = fields.Char()
    to_stage = fields.Char(required=True)
    user_id = fields.Many2one("res.users", default=lambda self: self.env.user, readonly=True)
    date = fields.Datetime(default=fields.Datetime.now, readonly=True)
