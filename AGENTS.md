# Project Rules — Odoo 20 Addons Workspace

This workspace runs **Odoo 20 Community** (`odoo:20` Docker image, `20.0-20261123`) with
PostgreSQL 17. All development is done in our own addons. Odoo core and vendor addons
are read-only references.

## Non-negotiable rules

### 1. Never modify Odoo 20 core or Odoo Community addons

- Core server code: `/usr/lib/python3/dist-packages/odoo/` (inside the `odoo` container).
- Community modules: `/usr/lib/python3/dist-packages/odoo/addons/`.
- Never edit, patch, monkey-patch, or overwrite core files. If core behavior must change,
  extend it from one of our modules (`_inherit`, view inheritance, `xpath`, `ir.config_parameter`).
- The core lives inside the Docker image; edits there are lost on recreate and are forbidden.

### 2. Only modify addons we own

- **Writable:** `addons/custom/<module>/` — mounted into the container as `/mnt/extra-addons`.
  This is the only place where module code is written.
- **Read-only (third-party vendor):** `addons/odoomates` (Odoo Mates), `addons/oca-reporting`,
  `addons/oca-server-ux`, `addons/oca-server-brand` (OCA). Never edit these directories.
  Depend on them or extend them from our own module.
- Project infrastructure (`docker-compose.yml`, `config/odoo.conf`, `docs/qa/`) may be changed
  only when the task explicitly requires it.

### 3. Every bug gets a test scenario, and every change gets a QA run

- When a bug is found, record it in `docs/qa/test-scenarios.md` **before** fixing
  (ID, steps to reproduce, expected result).
- Fixes must add an automated regression test in the owning module (`tests/`) whenever the
  bug is automatable; UI/manual-only cases stay documented in the QA file.
- Run the full QA protocol below after **any** change (new module, fix, refactor, config).
  Never report a task as complete without test evidence.

## Environment

| Item | Value |
| --- | --- |
| Compose file | `D:\Apps\odoo\docker-compose.yml` |
| Odoo URL | http://localhost:8069 |
| Database | `RUKUN` (existing, do not drop) |
| DB credentials | user `odoo` / password `odoo` (container `odoo-db-1`) |
| Our addons (host → container) | `addons/custom` → `/mnt/extra-addons` |
| Vendor addons (read-only) | `addons/odoomates`, `addons/oca-*` |
| Config | `config/odoo.conf` (`addons_path` includes `/mnt/extra-addons`) |

Note: Odoo logs `invalid addons directory '/mnt/extra-addons'` while the directory is empty.
It disappears as soon as the first module is added.

## QA protocol (mandatory)

Run from `D:\Apps\odoo`.

1. **Fresh install + tests on a throwaway database** (safe, does not touch `RUKUN`):

   ```bash
   docker compose run --rm odoo odoo -d qa_<module> -i <module> \
     --test-enable --test-tags /<module> --stop-after-init --no-http --without-demo=1
   ```

   Pass criteria: exit code `0`, log contains `0 failed, 0 error(s)`, no `Traceback`.
   To re-run tests after a code change: `-u <module>` instead of `-i <module>`.
   Drop `--test-tags /<module>` to also run the dependency modules' test suites.

   On Windows Git Bash, prefix with `MSYS_NO_PATHCONV=1`; otherwise `/module` is
   rewritten into a Windows path and no tests run.

2. **Upgrade check on the real database** (only after step 1 passes):

   ```bash
   docker compose stop odoo
   docker compose run --rm odoo odoo -d RUKUN -u <module> --stop-after-init --no-http
   docker compose start odoo
   ```

   Pass criteria: no `ERROR` / `CRITICAL` / `Traceback` in the output or in
   `docker compose logs --tail=100 odoo`.

3. **Clean up the throwaway database** (it was created by QA):

   ```bash
   docker exec -e PGPASSWORD=odoo odoo-db-1 psql -U odoo -d postgres \
     -c 'DROP DATABASE IF EXISTS qa_<module> WITH (FORCE);'
   ```

4. **Record the result** in `docs/qa/test-scenarios.md` (status + date + test reference).

## Module conventions

- Location: `addons/custom/<module_name>/` (snake_case, descriptive).
- `__manifest__.py`: `'version': '20.0.1.0.0'`, `'license'`, explicit `'depends'`, `'data'`.
- No new external Python dependencies unless discussed first.
- Security: `security/ir.model.access.csv` for every new model; record rules when needed.
- Tests: `tests/__init__.py` + `tests/test_*.py`, using `TransactionCase` / `Form`.
  Tag integration tests with `@tagged('post_install', '-at_install')`.
- Views: inherit existing views with `xpath`; never replace core views or templates.

## Bug workflow

1. Reproduce the bug and add an entry to `docs/qa/test-scenarios.md` (status: open).
2. Write a failing regression test (when automatable).
3. Fix it **only** inside `addons/custom/` (or override vendor/core behavior from there).
4. Run the QA protocol; update the scenario to passing with test reference and date.
5. If the root cause is in core/vendor code, document it and implement the fix as an
   override in our module — never edit the original file.
