"""Manual-test seed for Dana: the real RUKUN org (simple structure), users and employees.

Run against a database that has `dana` installed (not in production):

    docker exec -i odoo-odoo-1 odoo shell -d RUKUN --no-http < addons/custom/dana/tools/seed_test_data.py

Structure: top-level divisions (Corporate = RSS, Senior Living = RSL) with departments below.
Idempotent: existing records are reused by name and parent; old dummy records from the first
seed are archived (not deleted) so existing data keeps its references. Commits at the end.
The test password is below; it is for local manual testing only.
"""
from datetime import date

TEST_PASSWORD = "password"

company = env.company
env_ref = lambda xmlid: env.ref(xmlid).id  # noqa: E731

GROUPS = {
    "user": "dana.group_dana_user",
    "leader": "dana.group_dana_leader",
    "director": "dana.group_dana_director",
    "fm": "dana.group_dana_finance_manager",
    "staff": "dana.group_dana_finance_staff",
}

# login, display name, Dana roles, department key (None = no department)
USERS = [
    ("emir", "Emir", ["user", "leader", "director"], "CORP"),
    ("nashief", "Nashief", ["user", "leader"], "BD"),
    ("fandy", "Fandy", ["user", "leader"], "RS"),
    ("rani", "Rani", ["user", "leader"], "MKT_RSS"),
    ("denada", "Denada", ["user", "leader"], "CNS"),
    ("ryan", "Ryan Tejo", ["user", "leader"], "SL"),
    ("dwi", "Dwi Bagus", ["user"], "OPS"),
    ("awaliah", "Awaliah", ["user"], "ACT"),
    ("aufal", "Aufal", ["user"], "MKT_RSL"),
    ("noval", "Noval", ["user"], "LIFE"),
    ("yanthi", "Yanthi", ["user"], "RES"),
    # Finance is not in the org sheet; these are the company-wide Dana finance roles.
    ("sisca", "Sisca (Finance Manager)", ["user", "fm"], None),
    ("leo", "Leo (Finance Staff)", ["user", "staff"], None),
]

# key, name, parent key, manager login, is_division, division code, requires_director
# Division Director approval comes from the org sheet: RSS TRUE, RSL FALSE.
DEPARTMENTS = [
    ("CORP", "Corporate", None, "emir", True, "RSS", True),
    ("BD", "Brand & Development", "CORP", "nashief", False, None, True),
    ("RS", "Relation & Support", "CORP", "fandy", False, None, True),
    ("MKT_RSS", "Marketing", "CORP", "rani", False, None, True),
    ("CNS", "Counseling", "CORP", "denada", False, None, True),
    ("SL", "Senior Living", None, "ryan", True, "RSL", False),
    ("OPS", "Operation", "SL", "ryan", False, None, False),
    ("ACT", "Activity", "SL", "ryan", False, None, False),
    ("MKT_RSL", "Marketing", "SL", "ryan", False, None, False),
    ("LIFE", "Life Enrichment", "SL", "ryan", False, None, False),
    ("RES", "Residence", "SL", "ryan", False, None, False),
]

# Records from the first dummy seed: archived, not deleted.
OLD_USER_LOGINS = ["doni", "greg", "mira", "nanny", "susy", "rafi", "john"]
# Not in the org sheet; archived when empty (no employees, no sub-departments).
OLD_DEPARTMENT_NAMES = ["SL Operations", "SL Empty Dept (no manager)", "Corporate Ops", "Administration", "ICT"]

COMPANY_DEFAULTS = {"fm": "sisca", "staff": "leo", "director": "emir"}


def user_for(login):
    return env["res.users"].with_context(active_test=False).search(
        [("login", "=", login)], limit=1)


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
        user.write({"active": True, "group_ids": [(4, gid) for gid in group_ids]})
    return user


def ensure_employee(name, user, department):
    employee = env["hr.employee"].with_context(active_test=False).search(
        [("user_id", "=", user.id), ("company_id", "=", company.id)], limit=1)
    if not employee:
        employee = env["hr.employee"].create({"name": name, "user_id": user.id, "company_id": company.id})
    employee.active = True
    if department:
        employee.department_id = department.id
    return employee


def ensure_department(name, parent):
    dept = env["hr.department"].search(
        [("name", "=", name), ("parent_id", "=", parent.id if parent else False),
         ("company_id", "=", company.id)], limit=1)
    if not dept:
        dept = env["hr.department"].create({
            "name": name,
            "parent_id": parent.id if parent else False,
            "company_id": company.id,
        })
    dept.active = True
    return dept


# 1. Archive the first dummy seed.
for login in OLD_USER_LOGINS:
    old = user_for(login)
    if old:
        env["hr.employee"].with_context(active_test=False).search(
            [("user_id", "=", old.id)]).write({"active": False})
        old.active = False
for name in OLD_DEPARTMENT_NAMES:
    for old in env["hr.department"].search([("name", "=", name), ("company_id", "=", company.id)]):
        old.active = False

# 2. Users, departments (tree), employees, managers.
users = {login: ensure_user(login, name, roles) for login, name, roles, _dept in USERS}
# Confirm the seeded users: a first login is recorded, so they are not "invited" and can log in.
for user in users.values():
    if not user.login_date:
        env["res.users.log"].with_user(user).sudo().create({})

departments = {}
for key, name, parent_key, _mgr, _div, _code, _req in DEPARTMENTS:
    parent = departments[parent_key] if parent_key else False
    departments[key] = ensure_department(name, parent)

# Division codes are on divisions only; departments carry none.
for dept in env["hr.department"].search([("company_id", "=", company.id)]):
    if dept not in departments.values():
        dept.dana_code = False  # codes left from the first seed on records this seed does not use
for key, _name, _parent, _mgr, is_division, code, requires_director in DEPARTMENTS:
    dept = departments[key]
    dept.write({
        "dana_code": code if is_division else False,
        "dana_requires_director": requires_director,
    })

for login, name, _roles, dept_key in USERS:
    ensure_employee(name, users[login], departments[dept_key] if dept_key else False)

for key, _name, _parent, manager_login, *_rest in DEPARTMENTS:
    departments[key].manager_id = ensure_employee(
        [u[1] for u in USERS if u[0] == manager_login][0], users[manager_login], None).id

company.write({
    "dana_finance_manager_user_id": users[COMPANY_DEFAULTS["fm"]].id,
    "dana_finance_staff_user_id": users[COMPANY_DEFAULTS["staff"]].id,
    "dana_director_user_id": users[COMPANY_DEFAULTS["director"]].id,
})

# 3. Expense account for the budget: the company default, else the first expense account.
if not company.dana_expense_account_id:
    expense = env["account.account"].search(
        [("account_type", "in", ("expense", "expense_direct_cost")), ("company_ids", "in", company.ids)], limit=1)
    if expense:
        company.dana_expense_account_id = expense.id
    print("[seed] expense account:", company.dana_expense_account_id.display_name or "none")

# 4. Budget: one line per active department and per budgeted COA, this year and next.
# Each COA has its own budget position, so each COA is budgeted and checked separately.
BUDGET_COA_CODES = [
    "63110010",  # Phone & Internet
    "63110020",  # Water, Electricity, Gas
    "66110000",  # Office Supplies
    "65110150",  # Maintenance Costs
    "65110090",  # Shipping Costs
]
expense_account = company.dana_expense_account_id
budget_accounts = []
if expense_account:
    budget_accounts.append(("Dana expense", expense_account))
for code in BUDGET_COA_CODES:
    account = env["account.account"].search(
        [("code", "=", code), ("company_ids", "in", company.ids)], limit=1)
    if account:
        budget_accounts.append(("Dana " + account.name, account))
    else:
        print("[seed] COA not found, not budgeted:", code)
if budget_accounts:
    today = date.today()
    budget = env["account.budget"].search([("name", "=", "Dana test budget"), ("company_id", "=", company.id)], limit=1)
    if not budget:
        budget = env["account.budget"].create({
            "name": "Dana test budget",
            "date_from": date(today.year, 1, 1),
            "date_to": date(today.year + 1, 12, 31),
            "company_id": company.id,
        })
    if budget.state != "draft":
        budget.action_budget_draft()  # lines can only change in draft; re-confirmed below
    for position_name, account in budget_accounts:
        position = env["account.budget.position"].search(
            [("name", "=", position_name), ("company_id", "=", company.id)], limit=1)
        if not position:
            position = env["account.budget.position"].create({
                "name": position_name,
                "account_ids": [(6, 0, [account.id])],
                "company_id": company.id,
            })
        for dept in departments.values():
            if not env["account.budget.line"].search([
                ("budget_id", "=", budget.id),
                ("analytic_account_id", "=", dept.analytic_account_id.id),
                ("position_id", "=", position.id),
            ], limit=1):
                env["account.budget.line"].create({
                    "budget_id": budget.id,
                    "analytic_account_id": dept.analytic_account_id.id,
                    "position_id": position.id,
                    "date_from": date(today.year, 1, 1),
                    "date_to": date(today.year + 1, 12, 31),
                    "planned_amount": 100000000.0 if account == expense_account else 10000000.0,
                })
    budget.action_budget_confirm()
    print("[seed] budget:", budget.name, budget.state, "positions:", [name for name, _acc in budget_accounts])

env.cr.commit()
print("[seed] users:", sorted(users))
print("[seed] divisions:", {d.name: d.dana_code for d in departments.values() if d.dana_code})
print("[seed] departments:", {key: (dept.complete_name, dept.manager_id.name or '-') for key, dept in departments.items()})
print("[seed] password set for seeded users (see TEST_PASSWORD in this file)")
