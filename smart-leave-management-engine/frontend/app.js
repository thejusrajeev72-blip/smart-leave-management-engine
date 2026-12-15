const cfg = window.LEAVE_PORTAL_CONFIG;

// In-memory demo state for instant preview before AWS deployment
const state = {
  balances: [
    { leave_type: "SICK", display_name: "Sick Leave", annual_quota: 10, used_days: 2, remaining_days: 8, enforce_quota: true },
    { leave_type: "CASUAL", display_name: "Casual Leave", annual_quota: 12, used_days: 3, remaining_days: 9, enforce_quota: true },
    { leave_type: "EARNED", display_name: "Earned Leave", annual_quota: 15, used_days: 4, remaining_days: 11, enforce_quota: true },
    { leave_type: "UNPAID", display_name: "Unpaid Leave (LOP)", annual_quota: 999, used_days: 0, remaining_days: 999, enforce_quota: false },
  ],
  requests: [
    { request_id: "REQ-2026-A102C", employee_id: "EMP-1001", employee_name: "Aarav Nair", leave_type: "CASUAL", start_date: "2026-12-03", end_date: "2026-12-04", duration_days: 2, status: "APPROVED" },
    { request_id: "REQ-2026-B209F", employee_id: "EMP-1002", employee_name: "Meera Krishnan", leave_type: "EARNED", start_date: "2026-12-14", end_date: "2026-12-22", duration_days: 7, status: "PENDING_MANAGER" },
    { request_id: "REQ-2026-C311D", employee_id: "EMP-1003", employee_name: "Rohan Varma", leave_type: "SICK", start_date: "2026-12-16", end_date: "2026-12-17", duration_days: 2, status: "APPROVED" },
  ]
};

function calcWorkingDays(startStr, endStr) {
  if (!startStr || !endStr) return 0;
  const s = new Date(startStr + "T00:00:00");
  const e = new Date(endStr + "T00:00:00");
  if (e < s) return -1;
  let count = 0;
  for (let d = new Date(s); d <= e; d.setDate(d.getDate() + 1)) {
    const day = d.getDay();
    if (day !== 0 && day !== 6) count++;
  }
  return count;
}

function renderBalances() {
  const el = document.getElementById("balance-cards");
  el.innerHTML = state.balances.map(b => `
    <div class="balance-card">
      <div class="type">${b.display_name}</div>
      <div class="big">${b.enforce_quota ? b.remaining_days + " days" : "Unlimited"}</div>
      <div class="meta">${b.enforce_quota ? `Quota: ${b.annual_quota} | Used: ${b.used_days}` : "Unpaid (no quota deduction)"}</div>
    </div>
  `).join("");
}

function renderHistory() {
  const tbody = document.getElementById("history-tbody");
  const mine = state.requests.filter(r => r.employee_id === "EMP-1001");
  tbody.innerHTML = mine.map(r => `
    <tr>
      <td>${r.request_id}</td>
      <td>${r.leave_type}</td>
      <td>${r.start_date} to ${r.end_date}</td>
      <td>${r.duration_days}</td>
      <td><span class="badge ${r.status}">${r.status}</span></td>
    </tr>
  `).join("");
}

function renderPending() {
  const tbody = document.getElementById("pending-tbody");
  const pending = state.requests.filter(r => ["PENDING_MANAGER", "PENDING_HR", "ESCALATED_TO_HR"].includes(r.status));
  tbody.innerHTML = pending.length ? pending.map(r => `
    <tr>
      <td>${r.request_id}</td>
      <td>${r.employee_name}</td>
      <td>${r.leave_type}</td>
      <td>${r.start_date} to ${r.end_date}</td>
      <td>${r.duration_days}</td>
      <td><span class="badge ${r.status}">${r.status}</span></td>
      <td>
        <button class="action-btn approve" onclick="decide('${r.request_id}','APPROVE')">Approve</button>
        <button class="action-btn reject" onclick="decide('${r.request_id}','REJECT')">Reject</button>
      </td>
    </tr>
  `).join("") : `<tr><td colspan="7">No pending approvals.</td></tr>`;
}

function renderCalendar() {
  const monthVal = document.getElementById("calendar-month").value || "2026-12";
  const [yr, mo] = monthVal.split("-").map(Number);
  const firstDay = new Date(yr, mo - 1, 1).getDay();
  const daysInMonth = new Date(yr, mo, 0).getDate();
  const grid = document.getElementById("calendar-grid");

  const headers = ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"].map(d => `<div class="cal-head">${d}</div>`).join("");
  let cells = "";
  for (let i = 0; i < firstDay; i++) cells += `<div class="cal-day empty"></div>`;

  const approved = state.requests.filter(r => r.status === "APPROVED");
  for (let d = 1; d <= daysInMonth; d++) {
    const iso = `${yr}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const onLeave = approved.filter(r => r.start_date <= iso && iso <= r.end_date);
    const chips = onLeave.map(r => `<span class="cal-chip">${r.employee_name} (${r.leave_type})</span>`).join("");
    cells += `<div class="cal-day"><strong>${d}</strong>${chips}</div>`;
  }
  grid.innerHTML = headers + cells;
}

window.decide = function(reqId, decision) {
  const req = state.requests.find(r => r.request_id === reqId);
  if (!req) return;
  if (decision === "REJECT") {
    req.status = "REJECTED";
  } else if (req.status === "PENDING_MANAGER" && req.duration_days > 5) {
    req.status = "PENDING_HR";
  } else {
    req.status = "APPROVED";
    const bal = state.balances.find(b => b.leave_type === req.leave_type);
    if (bal && bal.enforce_quota) {
      bal.remaining_days = Math.max(0, bal.remaining_days - req.duration_days);
      bal.used_days += req.duration_days;
    }
  }
  renderAll();
};

function updatePreview() {
  const s = document.getElementById("start-date").value;
  const e = document.getElementById("end-date").value;
  const box = document.getElementById("duration-preview");
  const days = calcWorkingDays(s, e);
  if (days < 0) {
    box.textContent = "End date cannot be earlier than start date.";
  } else if (days > 0) {
    const route = days > 5 ? "Manager + HR Admin (Multi-level > 5 days)" : "Manager Approval";
    box.textContent = `Working days: ${days} | Workflow route: ${route}`;
  }
}

document.getElementById("start-date").addEventListener("change", updatePreview);
document.getElementById("end-date").addEventListener("change", updatePreview);
document.getElementById("calendar-month").addEventListener("change", renderCalendar);

document.getElementById("leave-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const leave_type = document.getElementById("leave-type").value;
  const start_date = document.getElementById("start-date").value;
  const end_date = document.getElementById("end-date").value;
  const days = calcWorkingDays(start_date, end_date);
  const fb = document.getElementById("form-feedback");

  if (days <= 0) {
    fb.style.color = "#b91c1c";
    fb.textContent = "Please choose a valid date range with at least 1 working day.";
    return;
  }

  const bal = state.balances.find(b => b.leave_type === leave_type);
  const overlap = state.requests.find(r =>
    r.employee_id === "EMP-1001" &&
    ["APPROVED", "PENDING_MANAGER", "PENDING_HR"].includes(r.status) &&
    start_date <= r.end_date && r.start_date <= end_date
  );

  const reqId = "REQ-2026-" + Math.random().toString(16).slice(2, 7).toUpperCase();
  let status = "PENDING_MANAGER";
  let msg = `Submitted ${reqId} (${days} day(s)). Routed to Manager via Step Functions.`;

  if (bal.enforce_quota && days > bal.remaining_days) {
    status = "AUTO_REJECTED";
    msg = `Auto-rejected (${reqId}): Insufficient ${bal.display_name} balance (${bal.remaining_days} left).`;
  } else if (overlap) {
    status = "AUTO_REJECTED";
    msg = `Auto-rejected (${reqId}): Overlaps with ${overlap.request_id} (${overlap.start_date} to ${overlap.end_date}).`;
  }

  state.requests.unshift({
    request_id: reqId, employee_id: "EMP-1001", employee_name: "Aarav Nair",
    leave_type, start_date, end_date, duration_days: days, status
  });

  fb.style.color = status === "AUTO_REJECTED" ? "#b91c1c" : "#0f766e";
  fb.textContent = msg;
  renderAll();
});

document.getElementById("download-csv-btn").addEventListener("click", () => {
  const rows = [["request_id","employee_id","employee_name","leave_type","start_date","end_date","duration_days","status"]];
  state.requests.forEach(r => rows.push([r.request_id, r.employee_id, r.employee_name, r.leave_type, r.start_date, r.end_date, r.duration_days, r.status]));
  const csv = rows.map(r => r.join(",")).join("\n");
  const blob = new Blob([csv], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "leave_report.csv";
  a.click();
});

document.getElementById("tab-employee").addEventListener("click", () => {
  document.getElementById("tab-employee").classList.add("active");
  document.getElementById("tab-manager").classList.remove("active");
  document.getElementById("view-employee").classList.add("active");
  document.getElementById("view-manager").classList.remove("active");
});

document.getElementById("tab-manager").addEventListener("click", () => {
  document.getElementById("tab-manager").classList.add("active");
  document.getElementById("tab-employee").classList.remove("active");
  document.getElementById("view-manager").classList.add("active");
  document.getElementById("view-employee").classList.remove("active");
});

function renderAll() {
  renderBalances();
  renderHistory();
  renderPending();
  renderCalendar();
}

renderAll();
