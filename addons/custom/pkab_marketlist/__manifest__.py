{
    "name": "PKAB - Marketlist",
    "version": "20.0.1.3.0",
    "category": "Purchases",
    "summary": "Marketlist purchase requests of stock products, received with barcode scanning",
    "author": "Internal",
    "license": "LGPL-3",
    "depends": [
        "dana",
        "pkab",
        "om_stock_barcode",
        "stock_account",
    ],
    "data": [
        "security/ir.access.csv",
        "views/pkab_marketlist_views.xml",
        "report/pkab_marketlist_report.xml",
        "views/pkab_marketlist_report_views.xml",
    ],
    "installable": True,
}
