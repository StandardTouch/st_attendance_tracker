from unittest import TestCase
from unittest.mock import patch

import frappe

from st_attendance_tracker.ui_shell import no_employee_landing, require_active_employee


class TestNoEmployeeLanding(TestCase):
    def test_hr_manager_goes_to_management_dashboard(self):
        with patch("frappe.get_roles", return_value=["HR Manager"]):
            self.assertEqual(no_employee_landing(), "/management-dashboard")

    def test_management_goes_to_management_dashboard(self):
        with patch("frappe.get_roles", return_value=["Management"]):
            self.assertEqual(no_employee_landing(), "/management-dashboard")

    def test_plain_user_gets_notice_page(self):
        with patch("frappe.get_roles", return_value=["Employee"]):
            self.assertEqual(no_employee_landing(), "/no-employee-access")

    def test_require_active_employee_redirects_instead_of_erroring(self):
        with patch("frappe.db.get_value", return_value=None), patch("frappe.get_roles", return_value=["Employee"]):
            with self.assertRaises(frappe.Redirect):
                require_active_employee()
            self.assertEqual(frappe.local.flags.redirect_location, "/no-employee-access")
