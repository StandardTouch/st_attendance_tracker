import frappe
from frappe.utils import today
from st_attendance_tracker.ui_shell import get_shell_context, redirect_for_design, require_active_employee


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=/my-history"
        raise frappe.Redirect

    redirect_for_design()

    employee = require_active_employee()

    context.no_cache = 1
    context.employee = employee
    context.date = today()
    context.title = "My History"
    context.st_shell = get_shell_context("history", employee)

    tours_seen = frappe.db.get_value("ST Tour Seen", frappe.session.user, "tours_seen") or ""
    context.show_tour_my_history = "my_history_v1" not in tours_seen.split(",")
