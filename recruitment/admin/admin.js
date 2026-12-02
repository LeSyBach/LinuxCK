"use strict";

const labels = {
  "server-1": "Máy 1", "worker-2": "Máy 2", "worker-3": "Máy 3", "worker-4": "Máy 4",
  server: "Điều phối", collector: "Thu thập", ai: "AI",
};
const stages = {ready: "Sẵn sàng", scanning: "Đang quét", classifying: "Đang phân loại", degraded: "Đang thử lại"};
const number = new Intl.NumberFormat("vi-VN");
const clock = new Intl.DateTimeFormat("vi-VN", {timeStyle: "medium", timeZone: "Asia/Ho_Chi_Minh"});
const timestamp = new Intl.DateTimeFormat("vi-VN", {dateStyle: "short", timeStyle: "medium", timeZone: "Asia/Ho_Chi_Minh"});
const refresh = document.querySelector("#refresh");
const notice = document.querySelector("#notice");
const nodes = document.querySelector("#nodes");
const template = document.querySelector("#node-template");
let running = false;
let timer;

function duration(seconds) {
  if (seconds == null) return "—";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor(seconds / 3600) % 24;
  const minutes = Math.floor(seconds / 60) % 60;
  if (!days && !hours && !minutes) return seconds + " giây";
  return [days && days + " ngày", hours && hours + " giờ", minutes + " phút"].filter(Boolean).join(" ");
}

function serviceText(service) {
  if (!service) return "Chưa có tín hiệu";
  if (!service.online) return "Mất tín hiệu";
  return stages[service.stage] || "Đang hoạt động";
}

function renderNode(node) {
  const fragment = template.content.cloneNode(true);
  const primary = node.services.server || node.services.collector;
  const ai = node.services.ai;
  const central = node.id === "server-1";
  const set = (key, text) => { fragment.querySelector('[data-key="' + key + '"]').textContent = text; };
  fragment.querySelector("h3").textContent = labels[node.id];
  set("role", central ? "Máy chủ điều phối" : "Worker tuyển dụng");
  set("state", !primary ? "Chưa có tín hiệu" : primary.online ? "Đang hoạt động" : "Mất tín hiệu");
  fragment.querySelector(".badge").dataset.state = !primary ? "unknown" : primary.online ? "online" : "offline";
  set("primary-label", central ? "Điều phối" : "Thu thập");
  let activity = serviceText(primary);
  if (primary?.online && primary.scanning?.length) activity += " " + primary.scanning.join(", ");
  else if (primary?.online && primary.source_count) activity += " · " + number.format(primary.source_count) + " nguồn";
  if (primary?.online && primary.sent != null) {
    activity += " · " + number.format(primary.sent) + " tin đã gửi";
    if (primary.pending) activity += " · " + number.format(primary.pending) + " tin chờ gửi";
  }
  set("primary", activity);
  set("ai", serviceText(ai) + (ai?.mode ? " · " + (ai.mode === "api" ? "API" : "Local") : ""));
  set("classified", number.format(node.classified));
  set("uptime", duration(primary?.online ? primary.observed_session_seconds : null));
  set("total", duration(primary?.total_uptime));
  set("last", primary ? "Tín hiệu gần nhất " + timestamp.format(new Date(primary.last_seen)) : "Đang chờ tín hiệu từ " + labels[node.id]);
  return fragment;
}

function render(data) {
  for (const [key, count] of Object.entries(data.totals)) {
    const meter = document.getElementById(key);
    if (meter) meter.textContent = number.format(count);
  }
  nodes.replaceChildren(...data.nodes.map(renderNode));
  nodes.setAttribute("aria-busy", "false");
  const online = data.nodes.filter(node => (node.services.server || node.services.collector)?.online).length;
  document.querySelector("#online-count").textContent = online + "/4 máy phát tín hiệu";
  document.querySelector("#clock").textContent = "Cập nhật " + clock.format(new Date(data.updated_at));
  const errors = data.errors.map(error => {
    const li = document.createElement("li");
    const who = document.createElement("strong");
    who.textContent = labels[error.node] + " · " + labels[error.service];
    li.append(who, " — " + error.message + " · " + timestamp.format(new Date(error.at)));
    return li;
  });
  if (!errors.length) {
    const li = document.createElement("li");
    li.textContent = "Chưa ghi nhận lỗi.";
    errors.push(li);
  }
  document.querySelector("#errors").replaceChildren(...errors);
}

async function update() {
  if (running) return;
  clearTimeout(timer);
  running = true;
  refresh.disabled = true;
  try {
    const response = await fetch("/api/overview", {cache: "no-store", signal: AbortSignal.timeout(8000)});
    if (!response.ok) throw new Error("Overview unavailable");
    render(await response.json());
    notice.hidden = true;
  } catch {
    notice.hidden = false;
    notice.textContent = "Chưa lấy được dữ liệu mới. Kiểm tra kết nối máy 1 hoặc bấm Làm mới.";
    nodes.setAttribute("aria-busy", "false");
  } finally {
    running = false;
    refresh.disabled = false;
    if (!document.hidden) timer = setTimeout(update, 5000);
  }
}

const sessionsForm = document.querySelector("#sessions-form");
const sessionTotal = document.querySelector("#sessions-total");
const sessionRows = document.querySelector("#sessions-rows");
const sessionNote = document.querySelector("#sessions-note");
const previousSessions = document.querySelector("#sessions-prev");
const nextSessions = document.querySelector("#sessions-next");
let sessionRequest;
let sessionPage = 0;

async function loadSessions(page) {
  sessionRequest?.abort();
  const request = new AbortController();
  sessionRequest = request;
  const node = sessionsForm.elements.node.value;
  sessionNote.textContent = "Đang tải lịch sử phiên…";
  sessionTotal.textContent = "—";
  sessionRows.replaceChildren();
  previousSessions.disabled = true;
  nextSessions.disabled = true;
  try {
    const response = await fetch("/api/sessions/" + encodeURIComponent(node) + "?page=" + page, {
      cache: "no-store", signal: request.signal,
    });
    if (!response.ok) throw new Error("Session history unavailable");
    const data = await response.json();
    if (sessionRequest !== request) return;
    sessionPage = data.page;
    sessionTotal.textContent = duration(data.total_seconds);
    previousSessions.disabled = data.page === 0;
    nextSessions.disabled = !data.has_next;
    sessionNote.textContent = data.sessions.length ? "Trang " + (data.page + 1) : "Chưa có phiên được ghi nhận.";
    for (const session of data.sessions) {
      const row = document.createElement("tr");
      for (const [label, content] of [
        ["Bắt đầu", timestamp.format(new Date(session.started_at))],
        ["Kết thúc / tín hiệu cuối", session.active ? "Đang chạy" : timestamp.format(new Date(session.last_seen))],
        ["Thời gian ghi nhận", duration(session.seconds) + (session.partial ? " (một phần)" : "")],
      ]) {
        const cell = row.insertCell();
        cell.dataset.label = label;
        cell.textContent = content;
      }
      sessionRows.append(row);
    }
  } catch {
    if (sessionRequest === request) sessionNote.textContent = "Chưa tải được lịch sử. Bấm Xem phiên để thử lại.";
  }
}

sessionsForm.addEventListener("submit", event => {
  event.preventDefault();
  loadSessions(0);
});
sessionsForm.addEventListener("change", () => loadSessions(0));
previousSessions.addEventListener("click", () => loadSessions(sessionPage - 1));
nextSessions.addEventListener("click", () => loadSessions(sessionPage + 1));
loadSessions(0);

const historyForm = document.querySelector("#history-form");
const historyState = document.querySelector("#history-state");
const historyChart = document.querySelector("#history-chart");
const historyRows = document.querySelector("#history-rows");
let currentHistory;

function appendActivityResult(cell, event) {
  const scan = event.scan_counts;
  if (event.service === "collector" && scan) {
    const summary = document.createElement("strong");
    summary.className = "scan-found";
    summary.textContent = (event.error ? "Đã đọc " : "Tìm thấy ") + number.format(scan.found) + " tin";
    cell.append(summary);
    const details = document.createElement("dl");
    details.className = "scan-breakdown";
    const outcomes = [
      ["Trùng", scan.duplicate],
      ["Không phù hợp", scan.filtered],
      ["Lưu mới", scan.saved],
    ];
    if (scan.unreadable) outcomes.push(["Không xử lý được", scan.unreadable]);
    for (const [label, value] of outcomes) {
      const item = document.createElement("div");
      const name = document.createElement("dt");
      const count = document.createElement("dd");
      name.textContent = label;
      count.textContent = number.format(value);
      if (label === "Lưu mới" && value > 0) item.classList.add("scan-saved");
      item.append(name, count);
      details.append(item);
    }
    cell.append(details);
  } else if (event.service === "collector") {
    cell.textContent = event.jobs == null ? "Chưa có số liệu chi tiết"
      : number.format(event.jobs) + " tin lưu mới · Chưa có số liệu chi tiết";
  } else if (!event.error) {
    cell.textContent = event.jobs == null ? "Đã xử lý" : number.format(event.jobs) + " tin";
  }
  if (event.error) {
    const note = document.createElement("p");
    note.className = "scan-error";
    note.textContent = (scan ? "Lượt quét chưa hoàn tất · " : "Lỗi · ") + event.error;
    cell.append(note);
  }
}

async function loadHistory() {
  currentHistory?.abort();
  const request = new AbortController();
  currentHistory = request;
  const node = historyForm.elements.node.value;
  const days = historyForm.elements.days.value;
  historyState.textContent = "Đang tải nhật ký…";
  historyChart.replaceChildren();
  historyRows.replaceChildren();
  try {
    const result = await fetch("/api/activity/" + encodeURIComponent(node) + "?days=" + days,
      {cache: "no-store", signal: request.signal});
    if (!result.ok) throw new Error("History unavailable");
    const data = await result.json();
    if (currentHistory !== request) return;
    const totals = data.daily.reduce((sum, day) => ({
      tasks: sum.tasks + day.tasks, seconds: sum.seconds + day.seconds, errors: sum.errors + day.errors,
    }), {tasks: 0, seconds: 0, errors: 0});
    historyState.textContent = totals.tasks ? number.format(totals.tasks) + " lượt · " +
      duration(Math.round(totals.seconds)) + " xử lý · " + number.format(totals.errors) +
      " lỗi. Bảng bên dưới hiển thị tối đa 50 lượt gần nhất." : "Chưa có lượt xử lý được ghi nhận.";
    const max = Math.max(1, ...data.daily.map(entry => entry.seconds));
    for (const entry of data.daily) {
      const bar = document.createElement("li");
      const legend = document.createElement("span");
      const meter = document.createElement("meter");
      legend.textContent = entry.day.split("-").reverse().join("/") + " · " + labels[entry.service];
      meter.max = max;
      meter.value = entry.seconds;
      meter.setAttribute("aria-label", legend.textContent);
      const value = document.createElement("span");
      value.textContent = duration(Math.round(entry.seconds)) + " · " + number.format(entry.tasks) + " lượt"
        + (entry.errors ? " · " + entry.errors + " lỗi" : "");
      bar.append(legend, meter, value);
      historyChart.append(bar);
    }
    for (const event of data.events) {
      const row = document.createElement("tr");
      const actionLabel = {ai: "Phân loại tin ", collector: "Quét ", server: "Gửi Telegram cho tin "};
      const action = actionLabel[event.service] + event.label;
      const elapsed = Math.max(0, (new Date(event.ended) - new Date(event.started)) / 1000);
      for (const [label, content] of [
        ["Công việc", action],
        ["Bắt đầu", timestamp.format(new Date(event.started))],
        ["Kết thúc", timestamp.format(new Date(event.ended))],
        ["Thời lượng", elapsed < 1 ? "< 1 giây" : duration(Math.round(elapsed))],

      ]) {
        const cell = row.insertCell();
        cell.dataset.label = label;
        cell.textContent = content;
      }
      const resultCell = row.insertCell();
      resultCell.dataset.label = "Kết quả";
      const contents = document.createElement("div");
      appendActivityResult(contents, event);
      resultCell.append(contents);
      historyRows.append(row);
    }
  } catch {
    if (currentHistory === request) historyState.textContent = "Chưa tải được nhật ký. Bấm Xem nhật ký để thử lại.";
  }
}

historyForm.addEventListener("submit", event => {
  event.preventDefault();
  loadHistory();
});
historyForm.addEventListener("change", loadHistory);
loadHistory();

const showActivity = document.querySelector("#show-activity");
const showStored = document.querySelector("#show-stored");
const activityPanel = document.querySelector("#activity-panel");
const storedPanel = document.querySelector("#stored-panel");
const storedJobsChart = document.querySelector("#stored-jobs-chart");
const storedJobsNote = document.querySelector("#stored-jobs-note");
const storedJobsRows = document.querySelector("#stored-jobs-rows");
const previousJobs = document.querySelector("#stored-jobs-prev");
const nextJobs = document.querySelector("#stored-jobs-next");
let storedJobsPage = 0;

async function loadStoredJobs(page) {
  previousJobs.disabled = true;
  nextJobs.disabled = true;
  storedJobsNote.textContent = "Đang tải lịch sử tin…";
  try {
    const response = await fetch("/api/stored-jobs?page=" + page, {cache: "no-store", signal: AbortSignal.timeout(8000)});
    if (!response.ok) throw new Error("Stored job history unavailable");
    const data = await response.json();
    storedJobsPage = data.page;
    previousJobs.disabled = data.page === 0;
    nextJobs.disabled = !data.has_next;
    storedJobsNote.textContent = data.total ? number.format(data.total) + " tin đã lưu · Trang " + (data.page + 1) : "Chưa có tin đã lưu.";
    const rows = data.jobs.map(job => {
      const row = document.createElement("tr");
      const opening = row.insertCell();
      opening.dataset.label = "Tin tuyển dụng";
      const title = document.createElement(/^https:\/\//i.test(job.url || "") ? "a" : "span");
      title.textContent = job.title || "Tin tuyển dụng";
      if (title instanceof HTMLAnchorElement) {
        title.href = job.url;
        title.target = "_blank";
        title.rel = "noopener noreferrer";
      }
      opening.append(title);
      if (job.company) opening.append(document.createElement("br"), job.company);
      for (const [label, text] of [
        ["Worker phát hiện lúc", job.collected_at ? timestamp.format(new Date(job.collected_at)) : "—"],
        ["Máy 1 nhận lúc", timestamp.format(new Date(job.received_at))],
        ["Nguồn", job.source || "Chưa có dữ liệu"],
        ["Máy phân loại", labels[job.ai_worker] || job.ai_worker || "Chưa có dữ liệu"],
      ]) {
        const cell = row.insertCell();
        cell.dataset.label = label;
        cell.textContent = text;
      }
      return row;
    });
    storedJobsRows.replaceChildren(...rows);
    const max = Math.max(1, ...data.daily.map(day => day.jobs));
    storedJobsChart.replaceChildren(...data.daily.map(day => {
      const row = document.createElement("li");
      const date = document.createElement("span");
      date.textContent = day.day.split("-").reverse().join("/");
      const meter = document.createElement("meter");
      meter.max = max;
      meter.value = day.jobs;
      meter.setAttribute("aria-label", "Số tin ngày " + date.textContent);
      const count = document.createElement("span");
      count.textContent = number.format(day.jobs) + " tin";
      row.append(date, meter, count);
      return row;
    }));
  } catch {
    storedJobsNote.textContent = "Chưa tải được lịch sử tin. Bấm Làm mới để thử lại.";
  }
}

previousJobs.addEventListener("click", () => loadStoredJobs(storedJobsPage - 1));
nextJobs.addEventListener("click", () => loadStoredJobs(storedJobsPage + 1));
function selectHistory(showCollected) {
  showActivity.setAttribute("aria-pressed", String(!showCollected));
  showStored.setAttribute("aria-pressed", String(showCollected));
  activityPanel.hidden = showCollected;
  storedPanel.hidden = !showCollected;
  if (showCollected) loadStoredJobs(storedJobsPage);
}

showActivity.addEventListener("click", () => selectHistory(false));
showStored.addEventListener("click", () => selectHistory(true));

refresh.addEventListener("click", () => {
  update();
  if (storedPanel.hidden) loadHistory();
  else loadStoredJobs(storedJobsPage);
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) clearTimeout(timer);
  else update();
});
update();
