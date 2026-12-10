{
    "name": "Dana - Cash Outflow Approval",
    "version": "20.0.1.1.0",
    "category": "Accounting/Accounting",
    "summary": "Multi-stage cash advance request, approval, disbursement and settlement",
    "author": "Internal",
    "license": "LGPL-3",
    "depends": [
        "account",
        "hr",
        "mail",
    ],
    "data": [
        "security/dana_security.xml",
        "security/ir.access.csv",
        "data/ir_sequence_data.xml",
        "views/dana_request_views.xml",
        "views/res_company_views.xml",
        "views/dana_menus.xml",
    ],
    "installable": True,
    "application": True,
}
