"""My History shows overtime hours only to the users listed in api.OVERTIME_IN_HISTORY_USERS."""
import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from st_attendance_tracker import api
from st_attendance_tracker.api import get_my_history, submit_eod_log, submit_morning_log
from st_attendance_tracker.calendar_api import get_calendar_range
from st_attendance_tracker.st_attendance_tracker.doctype.daily_work_log.test_daily_work_log import _make_employee


class TestHistoryOvertime(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.set_user("Administrator")
        company = frappe.db.get_single_value("Global Defaults", "default_company") or "_Test Company"
        dept = (frappe.db.get_value("Department", {"department_name": "_QA Dept", "company": company}, "name")
                or f"_QA Dept - {company}")
        cls.shown = "qa_ot_shown@test.example.com"
        cls.hidden = "qa_ot_hidden@test.example.com"
        cls.emp_shown = _make_employee("QAOtShown", dept, cls.shown, ["Employee"])
        cls.emp_hidden = _make_employee("QAOtHidden", dept, cls.hidden, ["Employee"])
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        frappe.set_user("Administrator")
        cls._cleanup()
        for e in (cls.emp_shown, cls.emp_hidden):
            frappe.db.sql("DELETE FROM `tabEmployee` WHERE name=%s", e)
        for u in (cls.shown, cls.hidden):
            frappe.db.sql("DELETE FROM `tabUser` WHERE email=%s", u)
        frappe.db.commit()

    @classmethod
    def _cleanup(cls):
        names = (cls.emp_shown, cls.emp_hidden)
        frappe.db.sql("DELETE FROM `tabTask Entry` WHERE parent IN (SELECT name FROM `tabDaily Work Log` WHERE employee IN %s)", (names,))
        frappe.db.sql("DELETE FROM `tabDaily Work Log` WHERE employee IN %s", (names,))
        frappe.db.sql("DELETE FROM `tabEmployee Checkin` WHERE employee IN %s", (names,))
        frappe.db.commit()

    def setUp(self):
        frappe.set_user("Administrator")
        for p in (patch("st_attendance_tracker.time_utils.get_checkout_cutoff", return_value=24 * 60 - 1),
                  patch.object(api, "OVERTIME_IN_HISTORY_USERS", {self.shown})):
            p.start()
            self.addCleanup(p.stop)
        self._cleanup()

    def tearDown(self):
        frappe.set_user("Administrator")
        self._cleanup()

    def _day(self, user, task_time, half_day_session=None):
        frappe.set_user(user)
        kwargs = {"half_day_session": half_day_session} if half_day_session else {}
        submit_morning_log(new_tasks=json.dumps([{"description": "work"}]), login_time="06:00", work_location="Office", **kwargs)
        task = get_calendar_range(today(), today())["tasks"][0]
        submit_eod_log(lunch_from="", lunch_to="", logout_time="23:00",
                       task_updates=json.dumps([{"name": task["name"], "status": "Done", "actual_time": task_time}]),
                       adhoc_tasks="[]")

    def _row(self, user):
        frappe.set_user(user)
        return get_my_history(0)["logs"][0]

    def test_listed_user_sees_task_hours_above_a_full_day(self):
        self._day(self.shown, "10h")
        self.assertEqual(self._row(self.shown)["overtime_hours"], 2.0)

    def test_no_overtime_at_or_below_a_full_day(self):
        self._day(self.shown, "8h")
        self.assertEqual(self._row(self.shown)["overtime_hours"], 0)

    def test_other_users_get_no_overtime_field(self):
        self._day(self.hidden, "10h")
        row = self._row(self.hidden)
        self.assertNotIn("overtime_hours", row)
        self.assertNotIn("name", row)
