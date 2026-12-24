"""Create the RUKUN users of the people who used the former PKAB application.

Run it BEFORE tools/import_pkab.py: the import links old requests to users with the same e-mail address.

    docker compose run --rm -T -v ./private:/import/private:ro \
        odoo odoo shell -d <database> --no-http < tools/create_pkab_users.py

Reads private/pkab_people.csv (personal data, never in git) and handles only the rows with `access` = yes.
Per person: a user with the PKAB role and without a password, linked to an employee in the department.
No invitation is sent (Odoo only tells the old address of an existing user that it was replaced); set the passwords or send the invitations from Settings > Users afterwards.
Existing users keep what they have and only gain the PKAB role.
The column `existing_login` names the user a person already has: that user gets the real e-mail address, so the
import finds it, and the PKAB role.
The column `head_of` (department paths separated by ';') makes the person the manager of those departments.
`dana` sends its cash request approvals to the same manager, so a head also gets the `dana` Department Head role.
Without PKAB_USERS_COMMIT=1 everything is
rolled back: the run only reports.
"""
import csv
import os
import re

PEOPLE = os.environ.get("PKAB_USERS_FILE", "/import/private/pkab_people.csv")
COMMIT = os.environ.get("PKAB_USERS_COMMIT") == "1"
COMPANY = "PT RUKUN Sahabat Senior"
ROLES = {
    "requester": "pkab.group_pkab_user", "department head": "pkab.group_pkab_leader",
    "purchasing": "pkab.group_pkab_purchasing", "manager": "pkab.group_pkab_manager",
}


def read_people(path):
    """Rows marked for access. Spreadsheets may save with ';' instead of ','."""
    with open(path, encoding="utf-8-sig", newline="") as handle:
        first = handle.readline()
        handle.seek(0)
        rows = list(csv.DictReader(handle, delimiter=";" if first.count(";") > first.count(",") else ","))
    if rows and "access" not in rows[0]:
        raise SystemExit("The file has no column 'access'.")
    rows = [{key: (value or "").strip() for key, value in row.items() if key} for row in rows]
    answers = {row["access"].lower() for row in rows} - {"yes", "no", ""}
    if answers:
        raise SystemExit(f"Column 'access': use yes or no, found {sorted(answers)}")
    return [row for row in rows if row["access"].lower() == "yes"]


class Creator:

    def __init__(self, env):
        company = env["res.company"].search([("name", "=", COMPANY)])
        if len(company) != 1:
            raise SystemExit(f"Company {COMPANY!r} not found.")
        self.company = company
        self.env = env(context=dict(env.context, allowed_company_ids=company.ids, lang="en_US",
                                    no_reset_password=True, tracking_disable=True))

    def department(self, path):
        department = self.env["hr.department"]
        for name in path.split(" / "):
            department = department.search([
                ("name", "=", name), ("parent_id", "=", department.id), ("company_id", "=", self.company.id)])
            if len(department) != 1:
                return None
        return department

    @staticmethod
    def head_of(row):
        return [path.strip() for path in row.get("head_of", "").split(";") if path.strip()]

    def check(self, people):
        """Every problem at once, before anything is created."""
        problems, seen = [], set()
        for row in people:
            email = row["old_email"].lower()
            if not row["name"]:
                problems.append(f"{email}: no name")
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                problems.append(f"{row['name']}: '{email}' is not an e-mail address")
            login = row.get("existing_login")
            if login and not self.env["res.users"].search_count([("login", "=", login)]):
                problems.append(f"{row['name']}: no active user with the login '{login}'")
            if email in seen:
                problems.append(f"{email}: listed twice")
            seen.add(email)
            if row["suggested_pkab_role"].lower() not in ROLES:
                problems.append(f"{row['name']}: unknown role '{row['suggested_pkab_role']}'")
            if not self.department(row["suggested_department"]):
                problems.append(f"{row['name']}: department '{row['suggested_department']}' not found")
        heads = {}
        for row in people:
            for path in self.head_of(row):
                if not self.department(path):
                    problems.append(f"{row['name']}: head of '{path}', department not found")
                if row["suggested_pkab_role"].lower() == "requester":
                    problems.append(f"{row['name']}: heads '{path}' but has the role Requester")
                if path in heads:
                    problems.append(f"'{path}' has two heads: {heads[path]} and {row['name']}")
                heads[path] = row["name"]
        if problems:
            raise SystemExit("Nothing created:\n" + "\n".join(problems))

    def create(self, row):
        Users = self.env["res.users"].with_context(active_test=False)
        email, role = row["old_email"].lower(), row["suggested_pkab_role"].lower()
        department, group = self.department(row["suggested_department"]), self.env.ref(ROLES[role])
        user = Users.search([("login", "=ilike", row.get("existing_login") or email)], limit=1)
        if user and not user.active:
            print(f"SKIP {row['name']}: an archived user with this login exists. Activate it by hand if intended")
            return
        action = "kept" if user else "created"
        if user:
            user.group_ids = [(4, group.id)]
            if row.get("existing_login") and user.email != email:
                user.email = email
                action = f"{user.login} kept, e-mail address set"
        else:
            user = Users.create({
                "name": row["name"], "login": email, "email": email, "company_id": self.company.id,
                "company_ids": [(6, 0, self.company.ids)], "group_ids": [(6, 0, group.ids)]})
        employee = self.env["hr.employee"].search([("user_id", "=", user.id)], limit=1)
        if employee:
            state = f"employee kept in {employee.department_id.complete_name or 'no department'}"
            if not employee.department_id:
                employee.department_id = department
                state = "employee kept, department set"
        else:
            namesake = self.env["hr.employee"].search([("name", "=ilike", row["name"]), ("user_id", "=", False)])
            if len(namesake) == 1:
                employee, state = namesake, "existing employee linked"
                employee.user_id = user
                employee.department_id = employee.department_id or department
            else:
                employee, state = self.env["hr.employee"].create({
                    "name": row["name"], "user_id": user.id, "department_id": department.id,
                    "work_email": email, "company_id": self.company.id}), "employee created"
        print(f"USER {row['name']} | {role} | {department.complete_name} | user {action}, {state}")
        for path in self.head_of(row):
            headed = self.department(path)
            if headed.manager_id != employee:
                print(f"HEAD {path}: {headed.manager_id.name or 'nobody'} -> {row['name']}")
                headed.manager_id = employee
            user.group_ids = [(4, self.env.ref("dana.group_dana_leader").id)]
        if role == "department head" and not self.env["hr.department"].search_count(
                [("manager_id", "=", employee.id)]):
            manager = department.manager_id.name or "nobody"
            print(f"NOTE {row['name']} heads no department in Odoo, so receives no approvals "
                  f"({department.complete_name} is headed by {manager})")


def main(env):
    people = read_people(PEOPLE)
    creator = Creator(env)
    creator.check(people)
    for row in people:
        creator.create(row)
    creator.env.flush_all()
    print(f"COUNT marked for access: {len(people)}")
    if COMMIT:
        env.cr.commit()
        print("RESULT committed")
    else:
        env.cr.rollback()
        print("RESULT dry run, rolled back")


if "env" in globals():
    main(env)  # noqa: F821 (given by odoo shell)
