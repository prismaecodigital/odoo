# PKAB cut-over runbook

Moves RSS from the former PKAB application to Odoo (`RUKUN`, company PT RUKUN Sahabat Senior).
Background: [PKAB_IMPLEMENTATION_PLAN.md](PKAB_IMPLEMENTATION_PLAN.md), section 4.

## 1. Before the day

| # | What | Where | Done |
| --- | --- | --- | --- |
| 1 | Check the 31 rows and set `confirmed` to `yes`. The column `basis` says why each was chosen | `tools/pkab_department_map.csv` | [x] 2026-12-23 |
| 2 | Outgoing mail server, with a test mail. Without it, notices are only shown inside Odoo | Settings → Technical → Outgoing Mail Servers | [ ] |
| 3 | Heads: approvals of PKAB **and** `dana` go to the manager of the department. The column `head_of` in `private/pkab_people.csv` sets the active heads of the former application (Operation, Senior Care, Residence, both Marketing departments); `tools/create_pkab_users.py` applies it (decided 2026-12-24: they approve `dana` requests too, and Senior Care has one head). The other departments keep their head from the org sheet. Those users still need their real e-mail address instead of `@dana.test`; for people who are in the list, the column `existing_login` sets it | Employees → Departments, Settings → Users | [ ] |
| 4 | Users: requesters, heads and purchasing have an employee with a department, and a PKAB role (Requester, Department Head, Purchasing, Manager). `tools/create_pkab_users.py` does this for the people marked `yes` in the local file `private/pkab_people.csv` | Settings → Users | [ ] |
| 5 | Store keepers: Inventory user. No PKAB role needed | Settings → Users | [ ] |
| 6 | Vendors | Purchase → Vendors | [ ] |
| 7 | Accounting: valuation and accounts of the product category `Marketlist`; asset types on asset products | Inventory / Accounting | [ ] |
| 8 | Remove the 5 `Dummy` test products. Battery and Paper are used in test orders and receipts: archive those two | Inventory → Products | [ ] |
| 9 | Optional: activate Indonesian and set it on the users. Labels are included | Settings → Languages | [ ] |

The categories and products of row 7 are created by the import. Set their accounts right after step 5 below,
before the first receipt.

People without a matching user (same login, e-mail or old user name) are imported archived. If the users of row 4 have the
same e-mail address as in the old application, their old requests are linked to them. Create these users **before**
the import.

## 2. On the day

Run in the project folder. `DUMP` is the full path of the new dump file.

1. Make the old application read-only.
2. Take a dump of its database.

   ```bash
   mysqldump --single-transaction pkab > pkab_cutover.sql
   ```

3. Back up `RUKUN` and check that the file can be read.

   ```bash
   docker exec odoo-db-1 pg_dump -U odoo -Fc RUKUN > ../odoo-backups/RUKUN_before_pkab_import.dump
   ```

   ```bash
   docker exec -i odoo-db-1 pg_restore -l < ../odoo-backups/RUKUN_before_pkab_import.dump | tail -1
   ```

4. Dry run on `RUKUN`. It rolls everything back. Takes about 2 minutes.

   ```bash
   docker compose run --rm -T -v "$DUMP":/import/pkab.sql:ro -v ./tools:/import/tools:ro odoo odoo shell -d RUKUN --no-http < tools/import_pkab.py | grep -E "^(CHECK|COUNT|NOTE|RESULT)"
   ```

   Go on only when the `CHECK` lines agree: same number of records and same stages in the dump and in Odoo. Lines
   may differ only by `COUNT lines without quantity`. The last line must be `RESULT dry run, rolled back`.

5. Import: the same command with `-e PKAB_IMPORT_COMMIT=1`.

   ```bash
   docker compose run --rm -T -e PKAB_IMPORT_COMMIT=1 -v "$DUMP":/import/pkab.sql:ro -v ./tools:/import/tools:ro odoo odoo shell -d RUKUN --no-http < tools/import_pkab.py | grep -E "^(CHECK|COUNT|NOTE|RESULT)"
   ```

   The last line must be `RESULT committed`.

6. Check in Odoo: search an old number under PKAB → Requests and compare it with the old application; open one
   marketlist; submit one test request and let its head approve it.
7. Announce the change and replace the links to the old application.

## 3. Afterwards

- **Open requests** of archived people need an active user: set the person's user active, or let purchasing finish
  the request. A receipt that is not confirmed closes after 3 days.
- **Sent but unconfirmed marketlists** stay open in *Purchasing* (decision O5). Do not create an RFQ for goods that
  already arrived: receiving them would count the stock a second time. Purchasing closes them instead: filter
  *Imported and Not Received*, select one or many, *Close without Receipt*. This works only for imported requests
  without a purchase order and makes no stock move.
- **The import runs once.** A second run skips everything already imported and does not update it.

## 4. Going back

Restoring the backup removes everything entered in `RUKUN` after step 3, also in other modules. Decide before users
start working. Restore into a new database first, check it, and only then replace `RUKUN`.
