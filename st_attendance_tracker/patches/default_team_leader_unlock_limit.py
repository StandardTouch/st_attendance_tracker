"""A Single DocType with no saved row reads an Int field as 0, not its default.
Without this, HR ticking "Allow Team Leaders to Unlock Late Checkout" on a site that
never saved the settings would leave the monthly limit at 0 (nobody could unlock).
Store the default of 2 once; an existing saved value, including 0, is left alone."""
import frappe


def execute():
    singles = frappe.qb.DocType("Singles")
    saved = (frappe.qb.from_(singles).select(singles.value)
             .where((singles.doctype == "ST Attendance Settings") & (singles.field == "team_leader_unlock_limit"))
             ).run()
    if not saved:
        frappe.db.set_single_value("ST Attendance Settings", "team_leader_unlock_limit", 2)
