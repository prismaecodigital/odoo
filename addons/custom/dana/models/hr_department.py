from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrDepartment(models.Model):
    _inherit = "hr.department"

    _sql_constraints = [
        ("dana_code_company_uniq", "unique(dana_code, company_id)",
         "The Dana code must be unique within a company."),
    ]

    dana_code = fields.Char(
        string="Dana Code",
        help="Division code used in cash request numbers, e.g. RSL gives RSL/2612/001. "
        "Set it on top-level divisions only.",
    )
    dana_request_sequence_id = fields.Many2one(
        "ir.sequence", string="Dana Request Sequence", copy=False, readonly=True)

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

    def _dana_request_sequence(self):
        """Per-division numbering for cash requests: <division code>/YYMM/NNN, restarting each month."""
        self.ensure_one()
        if not self.dana_code:
            raise UserError(
                _("Set the Dana code on division %s before creating a cash request.", self.name))
        prefix = f"{self.dana_code}/%(y)s%(month)s/"
        sequence = self.sudo().dana_request_sequence_id
        if not sequence:
            sequence = self.env["ir.sequence"].sudo().create({
                "name": f"Dana Request {self.name}",
                "code": "dana.request.department",
                "prefix": prefix,
                "padding": 3,
                "use_date_range": True,
                "company_id": self.company_id.id,
            })
            self.sudo().dana_request_sequence_id = sequence
        elif sequence.prefix != prefix or sequence.padding != 3:
            sequence.write({"prefix": prefix, "padding": 3})
        return sequence

    @api.model
    def _dana_accessible_departments(self):
        """Departments the current user may pick on budget adjustments and additional limits.
        The Director and finance see all departments. Anyone else sees their own department, the
        departments they head, and every department of a division they head."""
        user = self.env.user
        departments = self.sudo().search([("company_id", "in", self.env.companies.ids)])
        if any(user.has_group(xmlid) for xmlid in (
                "dana.group_dana_director",
                "dana.group_dana_finance_manager",
                "dana.group_dana_finance_staff")):
            return departments
        Request = self.env["dana.request"].sudo()
        own = self.env["hr.employee"].sudo().search([("user_id", "=", user.id)]).department_id
        accessible = own
        for department in departments:
            leader, _division, head = Request._resolve_approvers(department)
            if user == leader or user == head:
                accessible |= department
        return accessible
