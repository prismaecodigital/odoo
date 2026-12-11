from odoo import api, fields, models


class HrDepartment(models.Model):
    _inherit = "hr.department"

    dana_requires_director = fields.Boolean(
        string="Dana: Director Approval",
        help="Requests from this division wait for the company Director after the division "
        "head. Enable it on the Corporate division only.",
    )
    analytic_account_id = fields.Many2one(
        "account.analytic.account",
        string="Dana Analytic Account",
        copy=False,
        readonly=True,
        help="Budget account of this department (plan 'Department'). Divisions have one too.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        departments = super().create(vals_list)
        departments._dana_ensure_analytic_account()
        return departments

    def write(self, vals):
        res = super().write(vals)
        if "name" in vals:
            for department in self.filtered("analytic_account_id"):
                department.analytic_account_id.sudo().name = department.name
        if {"manager_id", "parent_id"} & set(vals):
            # Approvers are stored on each request: refresh the requests of the changed
            # departments and their sub-departments, except locked (done) ones.
            requests = self.env["dana.request"].sudo().search(
                [("department_id", "child_of", self.ids), ("status", "!=", "done")]
            )
            requests._compute_approvers()
        return res

    @api.model
    def _dana_department_plan(self):
        plan = self.env["account.analytic.plan"].sudo().search([("name", "=", "Department")], limit=1)
        if not plan:
            plan = self.env["account.analytic.plan"].sudo().create({"name": "Department"})
        return plan

    def _dana_ensure_analytic_account(self):
        """One analytic account per department, in the plan 'Department'."""
        plan = self._dana_department_plan()
        for department in self.filtered(lambda d: not d.analytic_account_id):
            account = self.env["account.analytic.account"].sudo().create({
                "name": department.name,
                "plan_id": plan.id,
                "company_id": department.company_id.id,
            })
            department.sudo().analytic_account_id = account
