/* Team Dashboard panel: Team Leader unlocks late checkout (limited per employee per
   month; the server enforces the limit and who may unlock). Needs frappe + #tlu-mount. */
(function () {
  var mount;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function render(rows) {
    mount.hidden = !rows.length;
    var panel = el('div', 'tlu');
    panel.setAttribute('aria-live', 'polite');
    panel.appendChild(el('div', 'tlu-head', 'Pending checkout requests'));
    rows.forEach(function (row) { panel.appendChild(renderRow(row)); });
    mount.replaceChildren(panel);
  }

  function renderRow(row) {
    var full = row.tl_quota_used >= row.tl_quota_limit;
    var item = el('div', 'tlu-row');
    item.appendChild(el('div', 'tlu-name', row.employee_name || row.employee));
    item.appendChild(el('div', 'tlu-meta', (row.department ? row.department + ' · ' : '') + 'Checkout for ' + row.date));
    item.appendChild(el('div', 'tlu-reason', row.reason ? 'Reason: ' + row.reason : 'No reason given'));
    var act = el('div', 'tlu-act');
    var input = el('input');
    input.type = 'text'; input.maxLength = 200; input.placeholder = 'Approval note (optional)';
    input.setAttribute('aria-label', 'Approval note for ' + (row.employee_name || row.employee));
    var btn = el('button', '', full ? 'Limit reached' : 'Unlock');
    btn.type = 'button'; btn.disabled = full;
    var quota = el('span', 'tlu-quota' + (full ? ' tlu-full' : ''),
      full ? 'Limit reached (' + row.tl_quota_used + ' of ' + row.tl_quota_limit + ' this month). HR must approve.'
           : row.tl_quota_used + ' of ' + row.tl_quota_limit + ' used this month');
    btn.onclick = function () { unlock(row, input, btn); };
    act.append(input, btn, quota);
    item.appendChild(act);
    return item;
  }

  function unlock(row, input, btn) {
    btn.disabled = true;
    frappe.call({
      method: 'st_attendance_tracker.api.unlock_late_checkout',
      type: 'POST',
      args: { employee: row.employee, date: row.date, reason: input.value.trim() },
      callback: load,
      error: function () { btn.disabled = false; btn.textContent = 'Retry'; load(); }
    });
  }

  function load() {
    frappe.call({
      method: 'st_attendance_tracker.api.get_team_late_checkout_requests',
      callback: function (r) { render(r.message || []); },
      error: function () { mount.hidden = true; }
    });
  }

  // This script can run in <head>, before #tlu-mount exists, and frappe is only
  // fully set up after the page loads (the dashboards use frappe.ready for this).
  function start() {
    mount = document.getElementById('tlu-mount');
    if (mount) load();
  }
  if (document.readyState === 'complete') start();
  else window.addEventListener('load', start);
})();
