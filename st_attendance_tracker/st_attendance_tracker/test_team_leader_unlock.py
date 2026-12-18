"""Team Leader late-checkout unlock: monthly quota shared by all of an employee's
Team Leaders, HR unlimited. See specs/team-leader-checkout-unlock.md."""
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, add_months, get_first_day, today
from frappe.utils.data import getdate

from st_attendance_tracker.api import (
    get_late_checkout_requests,
    get_team_late_checkout_requests,
    get_team_leaders,
    request_late_checkout_approval,
    unlock_late_checkout,
)
from st_attendance_tracker.patches.backfill_unlock_approver_type import execute as backfill
from st_attendance_tracker.st_attendance_tracker.doctype.daily_work_log.test_daily_work_log import (
    _make_employee,
)

PASSWORDLESS = "@test.example.com"


class TestTeamLeaderUnlock(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.set_user("Administrator")
        company = frappe.db.get_single_value("Global Defaults", "default_company") or "_Test Company"
        cls.dept = (frappe.db.get_value("Department", {"department_name": "_QA Dept", "company": company}, "name")
                    or f"_QA Dept - {company}")
        cls.users = {k: f"tlu_{k}{PASSWORDLESS}" for k in ("emp", "tl1", "tl2", "hr", "other")}
        roles = {"hr": ["HR Manager"]}
        cls.emps = {k: _make_employee(f"TLU{k.upper()}", cls.dept, u, roles.get(k, ["Employee"]))
                    for k, u in cls.users.items()}
        # tl1 leads emp through reports_to, tl2 through a Department Assignment row.
        frappe.db.set_value("Employee", cls.emps["emp"], "reports_to", cls.emps["tl1"])
        emp = frappe.get_doc("Employee", cls.emps["emp"])
        emp.set("department_assignments", [{"department": cls.dept, "team_leader": cls.emps["tl2"]}])
        emp.save(ignore_permissions=True)
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        frappe.set_user("Administrator")
        names = tuple(cls.emps.values())
        frappe.db.delete("Daily Work Log", {"employee": ["in", names]})
        frappe.db.delete("Employee Department Assignment", {"parent": ["in", names]})
        frappe.db.delete("Employee", {"name": ["in", names]})
        frappe.db.delete("User Permission", {"user": ["in", list(cls.users.values())]})
        frappe.db.delete("User", {"name": ["in", list(cls.users.values())]})
        frappe.db.commit()

    def setUp(self):
        frappe.set_user("Administrator")
        p = patch("st_attendance_tracker.time_utils.get_checkout_cutoff", return_value=22 * 60)
        p.start()
        self.addCleanup(p.stop)
        m = patch("frappe.sendmail")
        self.sendmail = m.start()
        self.addCleanup(m.stop)
        self.yesterday = add_days(today(), -1)
        # Tests below change the stored limit; put it back in tearDown, before its commit.
        self._saved_limit = self._limit_row()
        # The feature ships off; these tests exercise it on unless they say otherwise.
        e = patch("st_attendance_tracker.api._team_leader_unlock_enabled", return_value=True)
        self.enabled = e.start()
        self.addCleanup(e.stop)

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.delete("Singles", {"doctype": "ST Attendance Settings", "field": "team_leader_unlock_limit"})
        if self._saved_limit is not None:
            frappe.db.set_single_value("ST Attendance Settings", "team_leader_unlock_limit", self._saved_limit)
        frappe.db.delete("Daily Work Log", {"employee": self.emps["emp"]})
        frappe.db.commit()

    # ── helpers ──
    def _log(self, date, **extra):
        log = frappe.get_doc({
            "doctype": "Daily Work Log", "employee": self.emps["emp"], "date": date,
            "morning_submitted": 1, "login_time": "09:00:00", "work_location": "Office",
        })
        log.insert(ignore_permissions=True)
        if extra:
            frappe.db.set_value("Daily Work Log", log.name, extra)
        return log

    def _other_days_in_month_of(self, date, n):
        """n dates in the same calendar month as `date`, excluding yesterday and today."""
        first = get_first_day(date)
        days = [add_days(first, i) for i in range(28)]
        picked = [d for d in days if str(d) not in (str(self.yesterday), str(today()))][:n]
        return picked

    def _spend_quota(self, n, approver="Team Leader", month_of=None):
        for d in self._other_days_in_month_of(month_of or self.yesterday, n):
            self._log(d, checkout_unlocked=1, unlock_approver_type=approver)

    def _as(self, key):
        frappe.set_user(self.users[key])

    def _unlock(self, key, reason=None):
        self._as(key)
        return unlock_late_checkout(self.emps["emp"], str(self.yesterday), reason)

    def _log_now(self):
        return frappe.get_doc("Daily Work Log", {"employee": self.emps["emp"], "date": self.yesterday})

    # ── team leader resolution ──
    def test_team_leaders_are_reports_to_plus_assignments(self):
        self.assertEqual(set(get_team_leaders(self.emps["emp"])), {self.emps["tl1"], self.emps["tl2"]})

    def test_team_leaders_empty_for_unled_employee(self):
        self.assertEqual(get_team_leaders(self.emps["other"]), [])

    # ── authorization ──
    def test_reports_to_leader_unlocks_with_no_note(self):
        self._log(self.yesterday, )
        self.assertEqual(self._unlock("tl1")["status"], "unlocked")
        log = self._log_now()
        self.assertTrue(log.checkout_unlocked)
        self.assertEqual(log.unlock_approver_type, "Team Leader")
        self.assertEqual(log.unlocked_by, self.users["tl1"])
        self.assertFalse(log.unlock_reason)

    def test_assignment_leader_unlocks(self):
        self._log(self.yesterday)
        self._unlock("tl2", "ok")
        self.assertEqual(self._log_now().unlock_approver_type, "Team Leader")

    def test_stranger_and_self_cannot_unlock(self):
        self._log(self.yesterday)
        for key in ("other", "emp"):
            with self.assertRaises(frappe.PermissionError):
                self._unlock(key)
        self.assertFalse(self._log_now().checkout_unlocked)

    def test_user_without_employee_cannot_unlock(self):
        self._log(self.yesterday)
        frappe.set_user("Guest")
        with self.assertRaises(frappe.PermissionError):
            unlock_late_checkout(self.emps["emp"], str(self.yesterday))

    def test_direct_write_of_unlock_fields_by_team_leader_rejected(self):
        log = self._log(self.yesterday)
        self._as("tl1")
        doc = frappe.get_doc("Daily Work Log", log.name)
        doc.checkout_unlocked = 1
        doc.unlock_approver_type = "Team Leader"
        with self.assertRaises(frappe.PermissionError):
            doc.save()
        self.assertFalse(self._log_now().checkout_unlocked)

    # ── quota ──
    def test_third_unlock_blocked_for_either_leader_then_hr_allowed(self):
        self._spend_quota(2)
        self._log(self.yesterday)
        for key in ("tl1", "tl2"):
            with self.assertRaises(frappe.ValidationError):
                self._unlock(key)
        self.assertFalse(self._log_now().checkout_unlocked)
        self._unlock("hr")
        log = self._log_now()
        self.assertTrue(log.checkout_unlocked)
        self.assertEqual(log.unlock_approver_type, "HR")

    def test_quota_is_shared_between_leaders(self):
        d1, d2 = self._other_days_in_month_of(self.yesterday, 2)
        self._log(d1, checkout_unlocked=1, unlock_approver_type="Team Leader", unlocked_by=self.users["tl1"])
        self._log(self.yesterday)
        self._unlock("tl2")  # employee's 2nd, by the other leader
        self._log(d2)
        frappe.db.set_value("Daily Work Log", {"employee": self.emps["emp"], "date": d2}, "checkout_unlocked", 0)
        # 2 used (tl1 once + tl2 once): a 3rd by either leader is refused.
        with patch("st_attendance_tracker.api._is_allowed_late_checkout_approval_date", return_value=True):
            for key in ("tl1", "tl2"):
                self._as(key)
                with self.assertRaises(frappe.ValidationError):
                    unlock_late_checkout(self.emps["emp"], str(d2))

    def test_hr_unlocks_do_not_use_the_quota(self):
        self._spend_quota(2, approver="HR")
        self._log(self.yesterday)
        self._unlock("tl1")
        self.assertEqual(self._log_now().unlock_approver_type, "Team Leader")

    def test_quota_counts_by_log_month(self):
        self._spend_quota(2, month_of=add_months(self.yesterday, -1))
        self._log(self.yesterday)
        self._unlock("tl1")
        self.assertTrue(self._log_now().checkout_unlocked)

    def test_limit_zero_blocks_team_leaders_not_hr(self):
        self._log(self.yesterday)
        with patch("st_attendance_tracker.api._team_leader_unlock_limit", return_value=0):
            with self.assertRaises(frappe.ValidationError):
                self._unlock("tl1")
            self._unlock("hr")
        self.assertEqual(self._log_now().unlock_approver_type, "HR")

    def test_limit_is_read_from_settings(self):
        self._spend_quota(1)
        self._log(self.yesterday)
        frappe.db.set_single_value("ST Attendance Settings", "team_leader_unlock_limit", 1)
        with self.assertRaises(frappe.ValidationError):
            self._unlock("tl1")
        frappe.db.set_single_value("ST Attendance Settings", "team_leader_unlock_limit", 3)
        self._unlock("tl1")

    def test_unset_limit_defaults_to_two(self):
        frappe.db.delete("Singles", {"doctype": "ST Attendance Settings", "field": "team_leader_unlock_limit"})
        from st_attendance_tracker.api import _team_leader_unlock_limit
        self.assertEqual(_team_leader_unlock_limit(), 2)

    def test_repeat_unlock_does_not_double_count(self):
        self._spend_quota(1)
        self._log(self.yesterday)
        self._unlock("tl1")
        self.assertEqual(self._unlock("tl2")["status"], "unlocked")
        self.assertEqual(self._log_now().unlocked_by, self.users["tl1"])

    # ── request routing ──
    def _request(self):
        self._log(self.yesterday)
        self._as("emp")
        with patch("frappe.utils.now_datetime", return_value=frappe.utils.get_datetime(f"{today()} 09:00:00")):
            request_late_checkout_approval(str(self.yesterday), "forgot")
        return self.sendmail.call_args.kwargs["recipients"]

    def test_request_goes_to_team_leaders_while_quota_left(self):
        recipients = self._request()
        self.assertEqual(set(recipients), {self.users["tl1"], self.users["tl2"]})

    def test_request_goes_to_hr_when_quota_used_up(self):
        self._spend_quota(2)
        recipients = self._request()
        self.assertIn(self.users["hr"], recipients)
        self.assertNotIn(self.users["tl1"], recipients)

    def test_request_falls_back_to_hr_without_leader_email(self):
        with patch("st_attendance_tracker.api._get_team_leader_emails", return_value=[]):
            recipients = self._request()
        self.assertIn(self.users["hr"], recipients)

    # ── request lists ──
    def test_team_list_shows_requests_with_quota_to_both_leaders(self):
        self._spend_quota(1)
        self._request()
        for key in ("tl1", "tl2"):
            self._as(key)
            rows = get_team_late_checkout_requests()
            self.assertEqual([r.employee for r in rows], [self.emps["emp"]])
            self.assertEqual((rows[0].tl_quota_used, rows[0].tl_quota_limit), (1, 2))

    def test_team_list_empty_for_non_leader_and_hides_unlocked(self):
        self._request()
        self._as("other")
        self.assertEqual(get_team_late_checkout_requests(), [])
        self._unlock("tl1")
        self._as("tl2")
        self.assertEqual(get_team_late_checkout_requests(), [])

    def test_hr_list_has_quota_fields(self):
        self._spend_quota(2)
        self._request()
        self._as("hr")
        row = next(r for r in get_late_checkout_requests() if r.employee == self.emps["emp"])
        self.assertEqual((row.tl_quota_used, row.tl_quota_limit), (2, 2))

    # ── migration ──
    def test_backfill_marks_existing_unlocks_as_hr_and_is_idempotent(self):
        legacy = self._log(self.yesterday, checkout_unlocked=1)
        other = self._other_days_in_month_of(self.yesterday, 1)[0]
        tl_log = self._log(other, checkout_unlocked=1, unlock_approver_type="Team Leader")
        backfill()
        backfill()
        self.assertEqual(frappe.db.get_value("Daily Work Log", legacy.name, "unlock_approver_type"), "HR")
        self.assertEqual(frappe.db.get_value("Daily Work Log", tl_log.name, "unlock_approver_type"), "Team Leader")

    # ── master switch ──
    def test_switch_ships_off(self):
        import json
        from pathlib import Path
        path = Path(frappe.get_app_path("st_attendance_tracker", "st_attendance_tracker", "doctype",
                                        "st_attendance_settings", "st_attendance_settings.json"))
        field = next(f for f in json.loads(path.read_text())["fields"] if f["fieldname"] == "team_leader_unlock_enabled")
        self.assertEqual(str(field["default"]), "0")

    def test_switch_off_blocks_team_leader_but_not_hr(self):
        self.enabled.return_value = False
        self._log(self.yesterday)
        with self.assertRaises(frappe.PermissionError):
            self._unlock("tl1")
        self.assertEqual(self._unlock("hr")["status"], "unlocked")

    def test_switch_off_sends_request_to_hr_and_empties_team_list(self):
        self.enabled.return_value = False
        recipients = self._request()
        self.assertIn(self.users["hr"], recipients)
        self.assertNotIn(self.users["tl1"], recipients)
        self._as("tl1")
        self.assertEqual(get_team_late_checkout_requests(), [])
        self._as("hr")
        self.assertEqual(get_late_checkout_requests()[0].tl_quota_limit, 0)

    # ── default-limit patch ──
    def _limit_row(self):
        rows = frappe.db.sql("select value from tabSingles where doctype=%s and field=%s",
                             ("ST Attendance Settings", "team_leader_unlock_limit"))
        return rows[0][0] if rows else None

    def test_default_limit_patch_fills_missing_value_only(self):
        from st_attendance_tracker.patches.default_team_leader_unlock_limit import execute
        saved = self._limit_row()
        where = {"doctype": "ST Attendance Settings", "field": "team_leader_unlock_limit"}
        try:
            frappe.db.delete("Singles", where)
            execute()
            self.assertEqual(self._limit_row(), "2")
            frappe.db.set_single_value("ST Attendance Settings", "team_leader_unlock_limit", 0)
            execute()
            self.assertEqual(self._limit_row(), "0")
        finally:
            # Restore and commit here: addCleanup would run after tearDown's commit and be rolled back.
            frappe.db.delete("Singles", where)
            if saved is not None:
                frappe.db.set_single_value("ST Attendance Settings", "team_leader_unlock_limit", saved)
            frappe.db.commit()
