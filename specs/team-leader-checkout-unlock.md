# Team Leader Late Checkout Unlock (monthly quota)

## Goal
Let an employee's Team Leaders unlock a locked (past-cutoff) checkout, up to a monthly limit per employee (default 2). After the limit, only an HR Manager can unlock.

## User behavior
- Employee requests late checkout approval. A reason is mandatory (unchanged).
- Quota left (team-leader unlocks this month < limit): the request is emailed to the employee's Team Leaders. HR is not emailed.
- Quota used up: the request is emailed to HR Managers only.
- A Team Leader unlocks from the Team Dashboard. The approval note is optional (never mandatory for any approver).
- HR unlocks from the Management Dashboard (unchanged). HR can unlock at any time, regardless of quota. HR unlocks do not consume the Team Leader quota.
- The quota is per employee per calendar month, shared across all of that employee's Team Leaders. Example: leader A unlocks once, leader B unlocks once, then the 3rd unlock must come from HR.

## Current behavior
- `request_late_checkout_approval` (api.py) stores `unlock_requested_at` and reason, then emails HR Managers only.
- `unlock_late_checkout` (api.py) is HR Manager only. `_guard_unlock_fields` in `daily_work_log.py` allows only HR Manager/System Manager to change unlock fields.
- Only the previous working day (or today when past cutoff) can be unlocked (`_is_allowed_late_checkout_approval_date`).
- Team leader sources are inconsistent: `_get_team_members` uses the union of `reports_to` and Employee Department Assignment (EDA); `_get_team_leader_emails` uses EDA first and falls back to `reports_to` only when no rows exist.

## Constraints
- Server-side authorization only. Never trust client employee/role.
- Do not change scheduler, attendance rules or cutoff logic.
- Existing API contract of `unlock_late_checkout(employee, date, reason=None)` stays; response gains no required fields for existing callers (management dashboard x2).

## Data model impact
- Daily Work Log: new Select `unlock_approver_type` (blank / Team Leader / HR), read-only, set only by the server when unlocking.
- ST Attendance Settings: new Int `team_leader_unlock_limit`, default 2, minimum 0 (0 = Team Leaders cannot unlock).
- No new DocType.

## Team leader resolution
New single helper `get_team_leaders(employee)` = union of `Employee.reports_to` and all EDA `team_leader` rows for that employee (active employees only). Used by:
- notification routing (`_get_team_leader_emails`, so `reports_to` is no longer dropped when EDA rows exist),
- unlock authorization,
- the Team Dashboard pending-requests list (via existing `_get_team_members`, which already uses the same union; refactor to share code).
The "Team Lead" role is NOT used (it is derived from `reports_to` only).

## Permission model
`unlock_late_checkout`:
1. HR Manager: allowed, `unlock_approver_type = "HR"`, no quota check.
2. Caller's Employee is in `get_team_leaders(target employee)`: allowed if the quota is not used up, `unlock_approver_type = "Team Leader"`.
3. Caller is the target employee: denied (cannot self-approve), even if they lead others.
4. Anyone else: denied (PermissionError).
Quota used = count of Daily Work Log rows for the employee with `unlock_approver_type = "Team Leader"` and `date` in the log's calendar month. Counted by log date (the forgotten day), not the unlock date.
Quota exhausted for a Team Leader: throw "Team Leader unlock limit reached for this month. Ask HR to approve."
Race: take a row lock on the Employee (`for_update`) before counting, then save, so two leaders cannot both take the last slot.
Controller `_guard_unlock_fields`: allow the change when a server flag (`frappe.flags.in_team_leader_unlock`) is set by the API after authorization; direct REST/Desk writes by non-HR stay blocked.
Same previous-working-day rule applies to Team Leaders.

## API changes
- `unlock_late_checkout`: reason optional for every caller; authorization as above.
- `request_late_checkout_approval`: recipients chosen by quota (Team Leaders vs HR). If no Team Leader has an email, fall back to HR.
- New `get_team_late_checkout_requests()`: pending requests for employees the caller leads, plus each row's `quota_used` / `quota_limit`. Team Leader only; excludes the caller's own requests.
- `get_late_checkout_requests` (HR): add `tl_quota_used` / `tl_quota_limit` per row (additive).
- Email to the employee on approval is unchanged.

## UI states
- Team Dashboard: "Pending checkout requests" panel. Row: employee, date, reason, optional note input, Unlock button, label "1 of 2 used this month". Empty: "No pending requests." Quota used up: button disabled with "Limit reached - HR must approve". Error/retry and loading states as in the Management Dashboard panel.
- Management Dashboard panel: badge "TL limit used 2/2" per row.
- Late-checkout report: add "approved by role" column.
- Keyboard focus, aria-labels, narrow-viewport layout as in the existing panel.

## Migration/backfill
Idempotent patch (registered in `patches.txt`): set `unlock_approver_type = "HR"` for every existing log with `checkout_unlocked = 1` and blank type. Add the new setting default.

## Test plan
- Team Leader unlock 1 and 2 succeed; 3rd denied; HR then succeeds.
- Quota shared: leader A once + leader B once, then both denied.
- HR unlocks do not count toward the quota.
- Non-leader denied; self-approval denied; employee with only `reports_to` and employee with EDA rows (union) both resolve correctly.
- Optional note: unlock succeeds with empty reason for TL and HR.
- Request reason still mandatory.
- Month boundary: log dated last day of previous month counts in that month.
- Notification routing: quota left -> Team Leaders only; exhausted -> HR only; no TL email -> HR. No real email sent in tests.
- Direct REST write of unlock fields by a Team Leader (no API) is rejected.
- Backfill patch idempotent.
- Limit 0 and limit changed in settings.

## Risks
- Existing data where `reports_to` and EDA disagree: leaders newly gain visibility. Verify against real data before release.
- If a Team Leader has no user/email, notifications silently skip them; HR fallback covers the empty case.
- Quota counted by log date: a Team Leader unlock made in a new month for the previous month's last day consumes the previous month's quota.

## Open items (not blocking)
- Should HR get an FYI email when a Team Leader unlocks? Default: no.

## Master switch

`ST Attendance Settings.team_leader_unlock_enabled` (Check, default off). Off: requests go to HR only,
`unlock_late_checkout` rejects Team Leaders, `get_team_late_checkout_requests` returns nothing (the
Team Dashboard panel hides itself), and the HR list shows no TL quota. HR behavior never changes.
A site that never saved the setting reads it as off. The limit field only shows when the switch is on.
