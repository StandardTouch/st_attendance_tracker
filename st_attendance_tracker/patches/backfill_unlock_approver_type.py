"""Before Team Leaders could unlock checkout, every unlock was done by HR.
Mark those existing unlocks as HR so they never count toward the Team Leader
monthly limit. Safe to re-run: only rows with no approver type are touched."""
import frappe


def execute():
    log = frappe.qb.DocType("Daily Work Log")
    (
        frappe.qb.update(log)
        .set(log.unlock_approver_type, "HR")
        .where(log.checkout_unlocked == 1)
        .where((log.unlock_approver_type.isnull()) | (log.unlock_approver_type == ""))
    ).run()
