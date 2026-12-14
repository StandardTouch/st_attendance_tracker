"""Friendly notice page for authenticated users without an Active Employee record."""
import frappe


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=/daily-checkin-classic"
        raise frappe.Redirect

    has_employee = frappe.db.exists(
        "Employee", {"user_id": frappe.session.user, "status": "Active"}
    )
    if has_employee:
        frappe.local.flags.redirect_location = "/daily-checkin-classic"
        raise frappe.Redirect

    from st_attendance_tracker.ui_shell import no_employee_landing

    landing = no_employee_landing()
    if landing != "/no-employee-access":
        frappe.local.flags.redirect_location = landing
        raise frappe.Redirect

    user_doc = frappe.db.get_value(
        "User", frappe.session.user, ["full_name", "user_type"], as_dict=True
    ) or {}
    context.no_cache = 1
    context.user_email = frappe.session.user
    context.user_fullname = user_doc.get("full_name") or frappe.session.user
    context.is_desk_user = user_doc.get("user_type") == "System User"
