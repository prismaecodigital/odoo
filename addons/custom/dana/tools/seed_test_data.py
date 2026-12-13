"""Manual-test seed for Dana: divisions, departments, employees and one user per role.

Run against a database that has `dana` installed (not in production):

    docker exec -i odoo-odoo-1 odoo shell -d RUKUN --no-http < addons/custom/dana/tools/seed_test_data.py

Idempotent: existing logins, departments and employees are reused. Commits at the end.
The test password is below; it is for local manual testing only.
"""

TEST_PASSWORD = "DanaTest2026!"

company = env.company
env_ref = lambda xmlid: env.ref(xmlid).id  # noqa: E731

GROUPS = {
    "user": "dana.group_dana_user",
    "leader": "dana.group_dana_leader",
    "director": "dana.group_dana_director",
    "fm": "dana.group_dana_finance_manager",
    "staff": "dana.group_dana_finance_staff",
}

# login, display name, Dana roles, department code (None = no department)
USERS = [
    ("doni", "Doni (Staff, Senior Living)", ["user"], "SL-OPS"),
    ("greg", "Greg (Head, SL Operations)", ["user", "leader"], "SL-OPS"),
    ("mira", "Mira (Staff, SL Empty Dept)", ["user"], "SL-EMPTY"),
    ("nanny", "Nanny (Head of Senior Living)", ["user", "leader"], "SL"),
    ("susy", "Susy (Head, Corporate Ops)", ["user", "leader"], "CORP-OPS"),
    ("rafi", "Rafi (Staff, Corporate Ops)", ["user"], "CORP-OPS"),
    ("john", "John (Head of Corporate, Director)", ["user", "leader", "director"], "CORP"),
    ("sisca", "Sisca (Finance Manager)", ["user", "fm"], None),
    ("leo", "Leo (Finance Staff)", ["user", "staff"], None),
]

# code, name, parent code, manager login, is_division, requires_director
DEPARTMENTS = [
    ("SL", "Senior Living", None, "nanny", True, False),
    ("SL-OPS", "SL Operations", "SL", "greg", False, False),
    ("SL-EMPTY", "SL Empty Dept (no manager)", "SL", None, False, False),
    ("CORP", "Corporate", None, "john", True, True),
    ("CORP-OPS", "Corporate Ops", "CORP", "susy", False, False),
]

# Company defaults for finance and the Director (John is Corporate head and company Director).
COMPANY_DEFAULTS = {"fm": "sisca", "staff": "leo", "director": "john"}


def user_for(login):
    return env["res.users"].search([("login", "=", login)], limit=1)


def ensure_user(login, name, roles):
    user = user_for(login)
    group_ids = [env_ref("base.group_user")] + [env_ref(GROUPS[role]) for role in roles]
    if not user:
        user = env["res.users"].create({
            "name": name,
            "login": login,
            "email": "%s@dana.test" % login,
            "company_id": company.id,
            "company_ids": [(6, 0, [company.id])],
            "group_ids": [(6, 0, group_ids)],
            "password": TEST_PASSWORD,
        })
    else:
        user.write({"group_ids": [(4, gid) for gid in group_ids]})
    return user


def ensure_employee(name, user, department):
    employee = env["hr.employee"].search(
        [("user_id", "=", user.id), ("company_id", "=", company.id)], limit=1)
    if not employee:
        employee = env["hr.employee"].create({"name": name, "user_id": user.id, "company_id": company.id})
    if department:
        employee.department_id = department.id
    return employee


users = {login: ensure_user(login, name, roles) for login, name, roles, _dept in USERS}

departments = {}
for code, name, parent_code, _mgr, _div, _req in DEPARTMENTS:
    dept = env["hr.department"].search([("name", "=", name), ("company_id", "=", company.id)], limit=1)
    if not dept:
        dept = env["hr.department"].create({"name": name, "company_id": company.id})
    if not dept.dana_code:
        dept.dana_code = code
    departments[code] = dept
for code, name, parent_code, _mgr, _div, requires_director in DEPARTMENTS:
    dept = departments[code]
    dept.write({
        "parent_id": departments[parent_code].id if parent_code else False,
        "dana_requires_director": requires_director,
    })

# Each user's employee record goes into their department; managers are set on departments.
for login, name, _roles, dept_code in USERS:
    dept = departments[dept_code] if dept_code else False
    ensure_employee(name, users[login], dept)

for code, name, parent_code, manager_login, _div, _req in DEPARTMENTS:
    if manager_login:
        departments[code].manager_id = ensure_employee(
            [n for lg, n, *_ in USERS if lg == manager_login][0], users[manager_login], None).id
    else:
        departments[code].manager_id = False

company.write({
    "dana_finance_manager_user_id": users[COMPANY_DEFAULTS["fm"]].id,
    "dana_finance_staff_user_id": users[COMPANY_DEFAULTS["staff"]].id,
    "dana_director_user_id": users[COMPANY_DEFAULTS["director"]].id,
})

# Expense account for the budget: the company default, else the first expense account of the chart.
if not company.dana_expense_account_id:
    expense = env["account.account"].search(
        [("account_type", "in", ("expense", "expense_direct_cost")), ("company_ids", "in", company.ids)], limit=1)
    if expense:
        company.dana_expense_account_id = expense.id
    print("[seed] expense account:", company.dana_expense_account_id.display_name or "none")

# Budget for manual tests: one line per department on the Dana expense account, this year and next.
expense_account = company.dana_expense_account_id
if expense_account:
    budget = env["account.budget"].search([("name", "=", "Dana test budget"), ("company_id", "=", company.id)], limit=1)
    if not budget:
        from datetime import date
        today = date.today()
        budget = env["account.budget"].create({
            "name": "Dana test budget",
            "date_from": date(today.year, 1, 1),
            "date_to": date(today.year + 1, 12, 31),
            "company_id": company.id,
        })
        position = env["account.budget.position"].create({
            "name": "Dana expense",
            "account_ids": [(6, 0, [expense_account.id])],
            "company_id": company.id,
        })
        for dept in departments.values():
            env["account.budget.line"].create({
                "budget_id": budget.id,
                "analytic_account_id": dept.analytic_account_id.id,
                "position_id": position.id,
                "date_from": date(today.year, 1, 1),
                "date_to": date(today.year + 1, 12, 31),
                "planned_amount": 100000000.0,
            })
        budget.action_budget_confirm()
    print("[seed] budget:", budget.name, budget.state)

env.cr.commit()
print("[seed] users:", sorted(users))
print("[seed] departments:", {code: (dept.complete_name, dept.manager_id.name or '-') for code, dept in departments.items()})
print("[seed] password set for seeded users (see TEST_PASSWORD in this file)")
