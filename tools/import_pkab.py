"""Import the RSS records of the former PKAB application into PT RUKUN Sahabat Senior.

Run in `odoo shell` (see docs/PKAB_IMPLEMENTATION_PLAN.md, section 4):

    docker compose run --rm -T -v <dump.sql>:/import/pkab.sql:ro -v ./tools:/import/tools:ro \
        odoo odoo shell -d <database> --no-http < tools/import_pkab.py

Without PKAB_IMPORT_COMMIT=1 everything is rolled back: the run only reports. On a database whose name
does not start with `qa_`, committing also needs every row of the department map to be confirmed.
Records already imported are skipped (external ids `pkab_import.<table>_<id>`), so a run can be repeated.
"""
import csv
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta

DUMP = os.environ.get("PKAB_IMPORT_DUMP", "/import/pkab.sql")
MAP = os.environ.get("PKAB_IMPORT_MAP", "/import/tools/pkab_department_map.csv")
COMMIT = os.environ.get("PKAB_IMPORT_COMMIT") == "1"
COMPANY = "PT RUKUN Sahabat Senior"
BU_CODE = "RSS"
BATCH = 200

ITEM_STAGES = {
    "leader_acc": "leader", "purchasing_acc_1": "fpbd", "purchasing_acc_2": "funding",
    "purchasing_acc_3": "buying", "user_acc": "receiving", "selesai": "done", "cancel": "rejected",
}
MARKETLIST_STAGES = {
    "purchasing_ml_1": "fpbd", "purchasing_ml_2": "buying", "user_acc": "buying",
    "selesai": "done", "cancel": "rejected",
}
ROLE_GROUPS = {
    "User": "pkab.group_pkab_user", "Marketlist_User": "pkab.group_pkab_user",
    "Dept Head": "pkab.group_pkab_leader", "Purchasing": "pkab.group_pkab_purchasing",
}
# Unit in Odoo -> spellings in the dump. Names missing in Odoo are created as units of their own.
UNITS = {
    "Units": "pcs pc pcd unit unt buah biji butir satuan",
    "Dozens": "lusin", "kg": "kg kilo", "g": "gram gr g", "L": "liter l", "ml": "ml", "m": "meter m",
    "Pack": "pack packs pck bungkus", "Botol": "btl botol", "Tablet": "tablet tab", "Kapsul": "kapsul",
    "Strip": "strip srip", "Box": "box kotak", "Karton": "karton dus", "Tube": "tube", "Rim": "rim",
    "Pax": "pax", "Set": "set", "Sachet": "sachet", "Pail": "pail peil pel", "Tabung": "tabung",
    "Cup": "cup", "Bal": "bal", "Kaleng": "kaleng", "Lembar": "lembar", "Ikat": "iket ikat",
    "Papan": "papan", "Sisir": "sisir", "Ekor": "ekor", "Roll": "roll gulung", "Tangkai": "tangkai",
    "Pasang": "pasang", "Renceng": "renceng", "Kolf": "kolf", "Kodi": "kodi", "Jerigen": "drijen",
    "Porsi": "port", "Pot": "pot", "Keranjang": "keranjang",
}
UNIT_OF = {spelling: unit for unit, spellings in UNITS.items() for spelling in spellings.split()}

TOKEN = re.compile(r"'((?:[^'\\]|\\.|'')*)'|([^,()']+)|([(),])", re.S)
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "0": ""}


# ----------------------------------------------------------------------
# Reading the dump
# ----------------------------------------------------------------------

def read_dump(path):
    """{table: [{column: text or None}]} of a mysqldump file (one INSERT per line)."""
    columns, data, table = {}, defaultdict(list), None
    with open(path, encoding="utf-8", newline="\n") as dump:
        for line in dump:
            if match := re.match(r"CREATE TABLE `(\w+)`", line):
                table = match[1]
                columns[table] = []
            elif table and (match := re.match(r"  `(\w+)` ", line)):
                columns[table].append(match[1])
            elif line.startswith(")"):
                table = None
            elif match := re.match(r"INSERT INTO `(\w+)` VALUES ", line):
                names, rows, row = columns[match[1]], data[match[1]], None
                for token in TOKEN.finditer(line, match.end()):
                    text, raw, mark = token.groups()
                    if mark == "(":
                        row = []
                    elif mark == ")":
                        rows.append(dict(zip(names, row, strict=True)))
                        row = None
                    elif mark is None and row is not None:
                        if text is None:
                            row.append(None if raw == "NULL" else raw)
                        else:
                            text = text.replace("''", "'")
                            row.append(re.sub(r"\\(.)", lambda m: ESCAPES.get(m[1], m[1]), text, flags=re.S))
    return data


def parse_quantity(qty, unit):
    """(quantity, unit name, unit recognised) from the two free-text columns, e.g. '30', '30 tangkai'."""
    number = float(qty) if re.fullmatch(r"\s*\d+(\.\d+)?\s*", qty or "") else 0.0
    prefix, label = re.match(r"\s*(\d+(?:\.\d+)?)?\s*(.*)", (unit or "").lower(), re.S).groups()
    label = label.strip()
    if prefix and label and float(prefix) != number:
        number *= float(prefix)  # '1' of '500 gram'
    word = re.split(r"[^a-z]+", label)[0]
    return number, UNIT_OF.get(word, "Units"), not label or word in UNIT_OF


def to_datetime(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S") if text else None


def to_date(text):
    """MySQL lets '0000-00-00' through: no date."""
    return text if text and not text.startswith("0000") else False


def local_date(text):
    """The dump holds UTC timestamps; the application numbered by Jakarta date."""
    return (to_datetime(text) + timedelta(hours=7)).date()


# ----------------------------------------------------------------------
# Import
# ----------------------------------------------------------------------

class Importer:

    def __init__(self, env, data, mapping):
        self.company = env["res.company"].search([("name", "=", COMPANY)])
        if len(self.company) != 1:
            raise SystemExit(f"Company {COMPANY!r} not found.")
        self.env = env(context=dict(
            env.context, allowed_company_ids=self.company.ids, lang="en_US", tracking_disable=True,
            mail_create_nolog=True, mail_create_nosubscribe=True, mail_notrack=True,
            mail_activity_quick_update=True, no_reset_password=True))
        self.data, self.mapping = data, mapping
        self.bu = next(bu["id"] for bu in data["bus"] if bu["code"] == BU_CODE)
        self.count, self.notes = Counter(), []
        self.known = {
            row["name"]: row["res_id"] for row in self.env["ir.model.data"].search_read(
                [("module", "=", "pkab_import")], ["name", "res_id"])}

    def remember(self, names, records):
        self.env["ir.model.data"]._update_xmlids([
            {"xml_id": f"pkab_import.{name}", "record": record, "noupdate": True}
            for name, record in zip(names, records, strict=True)])
        self.known.update(zip(names, records.ids, strict=True))

    def run(self):
        items = [r for r in self.data["pkab_items"] if r["bu_id"] == self.bu]
        marketlists = [r for r in self.data["marketlist_order"] if r["bu_id"] == self.bu]
        self.lines = {
            "pkab_items": self.group("items", "pkab_id"),
            "marketlist_order": self.group("marketlist_order_item", "ml_id")}
        self.history = self.group("status_histories", "pkab_id")
        self.map_departments(items, marketlists)
        self.map_users(items, marketlists)
        self.map_units()
        self.map_products(marketlists)
        self.import_requests("pkab_items", items)
        self.import_requests("marketlist_order", marketlists)
        self.reconcile("pkab_items", items, ITEM_STAGES)
        self.reconcile("marketlist_order", marketlists, MARKETLIST_STAGES)

    def group(self, table, key):
        result = defaultdict(list)
        for row in self.data[table]:
            result[row[key]].append(row)
        return result

    # Master data ------------------------------------------------------

    def map_departments(self, items, marketlists):
        """Item requests carry a department; marketlists only carry a site."""
        Department = self.env["hr.department"]
        self.department, unknown = {}, []
        for row in self.mapping:
            department = Department
            for name in row["odoo_department"].split(" / "):
                department = Department.search([
                    ("name", "=", name), ("parent_id", "=", department.id),
                    ("company_id", "=", self.company.id)])
                if len(department) != 1:
                    unknown.append(row["odoo_department"])
                    break
            else:
                self.department[row["kind"], row["legacy_id"]] = department
        needed = {("dept", r["dept_id"]) for r in items} | {("site", r["site_id"]) for r in marketlists}
        missing = needed - set(self.department)
        if unknown or missing:
            raise SystemExit(f"Department map: not found in Odoo {sorted(set(unknown))}, not mapped {missing}")
        for division in {self.root(d) for d in self.department.values()}:
            if not division.pkab_code:
                if not division.dana_code:
                    raise SystemExit(f"Division {division.name} has no PKAB code.")
                division.pkab_code = division.dana_code
                self.notes.append(f"PKAB code {division.pkab_code} set on division {division.name}")

    @staticmethod
    def root(department):
        while department.parent_id:
            department = department.parent_id
        return department

    def map_users(self, items, marketlists):
        """Match by login or e-mail, then by the old user name; the others are created archived, only to keep the history."""
        Users = self.env["res.users"].with_context(active_test=False)
        requests = {r["id"] for r in items}
        needed = {r["user_id"] for r in items + marketlists}
        needed |= {h["user_id"] for r in requests for h in self.history[r]}
        roles = {r["id"]: r["title"] for r in self.data["roles"]}
        user_roles = defaultdict(set)
        for row in self.data["role_user"]:
            user_roles[row["user_id"]].add(roles[row["role_id"]])
        self.user = {}
        for row in self.data["users"]:
            if row["id"] not in needed:
                continue
            name, email = f"users_{row['id']}", row["email"].strip().lower()
            user = Users.browse(self.known.get(name, []))
            if not user:
                user = (Users.search([("login", "=ilike", email)], limit=1)
                        or Users.search([("email", "=ilike", email)], limit=1)
                        or Users.search([("login", "=ilike", row["username"].strip())], limit=1))
                self.count["users matched" if user else "users created (archived)"] += 1
            if not user:
                groups = {ROLE_GROUPS[r] for r in user_roles[row["id"]] if r in ROLE_GROUPS}
                user = Users.create({
                    "name": row["name"], "login": email, "email": email, "active": False,
                    "company_id": self.company.id, "company_ids": [(6, 0, self.company.ids)],
                    "group_ids": [(6, 0, [self.env.ref(g).id for g in groups or {"pkab.group_pkab_user"}])]})
            if name not in self.known:
                self.remember([name], user)
            self.user[row["id"]] = user

    def map_units(self):
        Uom = self.env["uom.uom"]
        self.unit = {}
        for name in UNITS:
            self.unit[name] = Uom.search([("name", "=", name)], limit=1)
            if not self.unit[name]:
                self.unit[name] = Uom.create({"name": name})
                self.count["units created"] += 1

    def map_products(self, marketlists):
        Product = self.env["product.product"].with_context(active_test=False)
        Category = self.env["product.category"]
        units = defaultdict(Counter)
        for order in marketlists:
            for line in self.lines["marketlist_order"][order["id"]]:
                units[line["item_id"]][parse_quantity(line["qty"], line["satuan"])[1]] += 1
        parent = Category.browse(self.known.get("categories", []))
        if not parent:
            parent = Category.create({"name": "Marketlist"})
            self.remember(["categories"], parent)
        categories = {}
        for row in self.data["categories"]:
            name = f"categories_{row['id']}"
            if name not in self.known:
                self.remember([name], Category.create({"name": row["name"].strip(), "parent_id": parent.id}))
            categories[row["id"]] = self.known[name]
        self.product = {}
        for row in self.data["marketlist_items"]:
            if row["id"] not in units:
                continue
            name = f"marketlist_items_{row['id']}"
            if name not in self.known:
                self.remember([name], Product.create({
                    "name": row["name"].strip(), "type": "consu", "is_storable": True,
                    "purchase_ok": True, "sale_ok": False, "categ_id": categories[row["category_id"]],
                    "uom_id": self.unit[units[row["id"]].most_common(1)[0][0]].id}))
                self.count["products created"] += 1
            self.product[row["id"]] = self.known[name]

    # Requests ---------------------------------------------------------

    def import_requests(self, table, rows):
        marketlist = table == "marketlist_order"
        stages = MARKETLIST_STAGES if marketlist else ITEM_STAGES
        rows = sorted((r for r in rows if f"{table}_{r['id']}" not in self.known),
                      key=lambda r: (r["created_at"], int(r["id"])))
        self.counters = {}
        for start in range(0, len(rows), BATCH):
            batch = rows[start:start + BATCH]
            requests = self.env["pkab.request"].create([self.request_vals(row, marketlist) for row in batch])
            requests.history_ids.unlink()  # the row of the import itself
            self.env["pkab.status.history"].create([
                vals for request, row in zip(requests, batch, strict=True)
                for vals in self.history_vals(request, row, marketlist)])
            by_stage = defaultdict(self.env["pkab.request"].browse)
            for request, row in zip(requests, batch, strict=True):
                by_stage[stages[row["status"]]] |= request
            for stage, records in by_stage.items():
                if stage == "leader":
                    self.ask_leader(records)
                else:
                    records.write({"stage": stage})
            self.remember([f"{table}_{row['id']}" for row in batch], requests)
            self.count[f"{table} imported"] += len(batch)
            self.env.flush_all()
            self.env.invalidate_all()
        self.continue_counters(marketlist)

    def request_vals(self, row, marketlist):
        kind = "marketlist" if marketlist else "item_request"
        department = self.department[("site", row["site_id"]) if marketlist else ("dept", row["dept_id"])]
        created = local_date(row["created_at"])
        lines, left_out = self.line_vals(row, marketlist)
        if marketlist:
            site = next(s["name"] for s in self.data["site"] if s["id"] == row["site_id"])
            texts = [f"{row['event']} ({site})"]
        else:
            texts = [row["ket"] if row["status"] != "cancel" else None]
        texts += left_out
        return {
            "name": self.next_name(self.root(department), kind, created),
            "legacy_code": row["code"],
            "request_type": kind,
            "company_id": self.company.id,
            "requester_id": self.user[row["user_id"]].id,
            "department_id": department.id,
            "request_date": created if marketlist else to_date(row["req_date"]) or created,
            "description": "\n".join(filter(None, texts)),
            "reject_reason": row["ket"] if not marketlist and row["status"] == "cancel" else False,
            "line_ids": [(0, 0, vals) for vals in lines],
        }

    def line_vals(self, row, marketlist):
        """Line values, and a text for each line without a quantity (Odoo requires one)."""
        table = "marketlist_order" if marketlist else "pkab_items"
        names = self.product_names if marketlist else None
        lines, left_out = [], []
        for sequence, line in enumerate(self.lines[table][row["id"]], 1):
            quantity, unit, recognised = parse_quantity(line["qty"], line["satuan"])
            details = line["notes"] if marketlist else line["spesifikasi"]
            name = names[line["item_id"]] if marketlist else (line["name"] or "").strip()
            name = name or (details or "").strip().split("\n")[0] or "(no name)"
            typed = f"{line['qty'] or ''} {line['satuan'] or ''}".strip()
            if not recognised:
                self.count["lines with an unknown unit (set to Units)"] += 1
            if quantity <= 0:
                self.count["lines without quantity (kept in the purpose text)"] += 1
                left_out.append(f"Not imported as a line (no quantity): {name}")
                continue
            vals = {
                "sequence": sequence, "name": name, "specifications": details, "product_qty": quantity,
                "uom_id": self.unit[unit].id, "legacy_quantity": typed}
            if marketlist:
                vals.update(
                    product_id=self.product[line["item_id"]], date_required=to_date(line["required_date"]),
                    legacy_received_qty=float(line["approved_qty"] or 0),
                    legacy_received_date=to_date(line["approved_date"]))
                if not vals["date_required"]:
                    self.count["marketlist lines with an empty (zero) required date"] += 1
            else:
                vals.update(brand=line["merk"])
            lines.append(vals)
        self.count[f"{table} lines imported"] += len(lines)
        return lines, left_out

    @property
    def product_names(self):
        if not hasattr(self, "_product_names"):
            self._product_names = {r["id"]: r["name"].strip() for r in self.data["marketlist_items"]}
        return self._product_names

    def history_vals(self, request, row, marketlist):
        if marketlist:  # the application kept no history of marketlists
            return [{"request_id": request.id, "to_stage": MARKETLIST_STAGES[row["status"]],
                     "user_id": request.requester_id.id, "date": to_datetime(row["created_at"])}]
        result, previous = [], False
        for step in sorted(self.history[row["id"]], key=lambda h: (h["created_at"], int(h["id"]))):
            stage = ITEM_STAGES[step["status"]]
            result.append({
                "request_id": request.id, "from_stage": previous, "to_stage": stage,
                "user_id": self.user[step["user_id"]].id, "date": to_datetime(step["created_at"])})
            previous = stage
        self.count["history rows imported"] += len(result)
        return result

    def ask_leader(self, requests):
        """Requests still waiting for the department head get a live approval request."""
        flow = self.env.ref("pkab.approval_flow_leader")
        for request in requests:
            if request.approver_leader_id and request.approver_leader_id != request.requester_id:
                request.write({"approval_state": "to_approve", "stage": "leader"})
                self.env["approval.request"].with_user(request.requester_id)._request(request, flow)
            else:
                request.write({"stage": "fpbd"})
                self.notes.append(f"{request.legacy_code}: no separate department head, moved to purchasing review")

    # Numbers ----------------------------------------------------------

    def next_name(self, division, kind, day):
        prefix = f"{division.pkab_code}/{'ML/' if kind == 'marketlist' else ''}{day:%y%m}/"
        if prefix not in self.counters:
            names = self.env["pkab.request"].search([
                ("name", "=like", f"{prefix}%"), ("company_id", "=", self.company.id)]).mapped("name")
            self.counters[prefix] = [division, day, max([int(n.rsplit("/", 1)[1]) for n in names], default=0)]
        self.counters[prefix][2] += 1
        return f"{prefix}{self.counters[prefix][2]:03d}"

    def continue_counters(self, marketlist):
        """New requests of an imported month continue after the imported numbers."""
        field = "pkab_marketlist_sequence_id" if marketlist else "pkab_sequence_id"
        for division, day, last in self.counters.values():
            month = division._pkab_ensure_month_range(division[field], day)
            if month.number_next_actual <= last:
                month.number_next_actual = last + 1

    # Check ------------------------------------------------------------

    def reconcile(self, table, rows, stages):
        """Every record of the dump is in Odoo, at the expected stage, with all its lines."""
        ids = [self.known[f"{table}_{row['id']}"] for row in rows]
        requests = self.env["pkab.request"].browse(ids)
        expected, found = Counter(stages[r["status"]] for r in rows), Counter(requests.mapped("stage"))
        source_lines = sum(len(self.lines[table][row["id"]]) for row in rows)
        wrong_code = sum(r.legacy_code != row["code"] for r, row in zip(requests, rows, strict=True))
        print(f"CHECK {table}: dump {len(rows)}, Odoo {len(requests.exists())}, codes differing {wrong_code}")
        print(f"CHECK {table}: stages in dump {dict(expected)}")
        print(f"CHECK {table}: stages in Odoo {dict(found)}")
        print(f"CHECK {table}: lines in dump {source_lines}, in Odoo {len(requests.line_ids)}")
        print(f"CHECK {table}: by division {dict(Counter(r.division_id.name for r in requests))}")


def main(env):
    with open(MAP, encoding="utf-8", newline="") as handle:
        mapping = list(csv.DictReader(handle))
    unconfirmed = [row for row in mapping if row["confirmed"].strip().lower() != "yes"]
    if COMMIT and unconfirmed and not env.cr.dbname.startswith("qa_"):
        raise SystemExit(f"{len(unconfirmed)} rows of the department map are not confirmed. Nothing imported.")
    importer = Importer(env, read_dump(DUMP), mapping)
    importer.run()
    for label, number in sorted(importer.count.items()):
        print(f"COUNT {label}: {number}")
    for note in importer.notes:
        print(f"NOTE {note}")
    if COMMIT:
        env.cr.commit()
        print("RESULT committed")
    else:
        env.cr.rollback()
        print("RESULT dry run, rolled back")


if "env" in globals():
    main(env)  # noqa: F821 (given by odoo shell)
