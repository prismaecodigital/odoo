def migrate(cr, version):
    # Sites were removed: the division is the cost tag. The site table holds no data on RUKUN.
    cr.execute("ALTER TABLE pkab_request DROP COLUMN IF EXISTS site_id")
    cr.execute("DROP TABLE IF EXISTS pkab_site CASCADE")
