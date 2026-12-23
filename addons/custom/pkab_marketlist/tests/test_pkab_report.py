from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestPkabMarketlistReport(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.po_double_validation = "one_step"
        cls.uom_unit = cls.env.ref("uom.product_uom_unit")
        cls.rice = cls.env["product.product"].create({
            "name": "QA Report Rice", "type": "consu", "is_storable": True,
            "uom_id": cls.uom_unit.id, "purchase_ok": True})
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.requester = Users.create({"name": "Report Requester", "login": "report_requester",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_user").id])]})
        cls.purchaser = Users.create({"name": "Report Purchaser", "login": "report_purchaser",
                                      "group_ids": [(6, 0, [cls.env.ref("pkab.group_pkab_purchasing").id])]})
        cls.division_a = cls.env["hr.department"].create({
            "name": "Report Division A", "pkab_code": "RPA", "company_id": cls.company.id})
        cls.division_b = cls.env["hr.department"].create({
            "name": "Report Division B", "pkab_code": "RPB", "company_id": cls.company.id})
        cls.vendor = cls.env["res.partner"].create({"name": "Report Vendor"})

    def _marketlist(self, division, request_date):
        return self.env["pkab.request"].with_user(self.requester).create({
            "request_type": "marketlist", "requester_id": self.requester.id,
            "department_id": division.id, "request_date": request_date,
            "line_ids": [(0, 0, {"name": "Rice", "product_id": self.rice.id,
                                 "product_qty": 2, "uom_id": self.uom_unit.id, "unit_price": 5.0})],
        })

    def _wizard(self, **vals):
        defaults = {"date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        defaults.update(vals)
        return self.env["pkab.marketlist.report.wizard"].with_user(self.purchaser).create(defaults)

    def test_period_filter_and_rejected_left_out(self):
        inside = self._marketlist(self.division_a, date(2026, 6, 1))
        outside = self._marketlist(self.division_a, date(2025, 6, 1))
        rejected = self._marketlist(self.division_a, date(2026, 6, 2))
        rejected.sudo().stage = "rejected"
        found = self._wizard()._get_requests()
        self.assertIn(inside, found)
        self.assertNotIn(outside, found)
        self.assertNotIn(rejected, found)

    def test_division_filter(self):
        in_a = self._marketlist(self.division_a, date(2026, 6, 1))
        in_b = self._marketlist(self.division_b, date(2026, 6, 1))
        found = self._wizard(division_ids=[(6, 0, self.division_b.ids)])._get_requests()
        self.assertIn(in_b, found)
        self.assertNotIn(in_a, found)

    def test_empty_result_is_refused(self):
        with self.assertRaises(UserError):
            self._wizard(date_from=date(2000, 1, 1), date_to=date(2000, 1, 31)).action_print()

    def test_dates_must_be_ordered(self):
        with self.assertRaises(ValidationError):
            self._wizard(date_from=date(2026, 6, 1), date_to=date(2026, 5, 1))

    def test_report_renders_the_lines(self):
        request = self._marketlist(self.division_a, date(2026, 6, 1))
        html = self.env["ir.actions.report"]._render_qweb_html(
            "pkab_marketlist.report_marketlist_document", request.ids)[0]
        self.assertIn(request.name, html.decode() if isinstance(html, bytes) else html)
        self.assertIn("Rice", html.decode() if isinstance(html, bytes) else html)
