"use strict";
const el = id => document.getElementById(id);
let data, received, page = 1, live = false;
const limit = 15;

function duration(seconds) {
  if (seconds === null) return "—";
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map(part => String(part).padStart(2, "0")).join(":");
}

function route(call) {
  return call.source === "HAMNET" ? "HAMNET → HOIP" : "HOIP → HAMNET";
}

function renderTable(id, calls, empty) {
  const box = el(id);
  if (!calls.length) {
    box.className = "empty";
    box.textContent = empty;
    return;
  }
  box.className = "";
  const table = document.createElement("table");
  const headings = ["Call", "Direction", "Started (UTC)", "Status", "Elapsed", "Talk time"];
  if (data.show_destination) headings.splice(2, 0, "Destination");
  const head = table.createTHead().insertRow();
  for (const label of headings) {
    const th = document.createElement("th");
    th.textContent = label;
    head.append(th);
  }
  const body = table.createTBody();
  for (const call of calls) {
    const row = body.insertRow();
    const values = ["#" + call.id, route(call), call.started.slice(0, 19).replace("T", " "),
                    call.status, duration(call.elapsed), duration(call.talk)];
    if (data.show_destination) values.splice(2, 0, call.destination || "—");
    values.forEach((value, i) => {
      const cell = row.insertCell();
      cell.dataset.label = headings[i];
      if (headings[i] === "Status") {
        const badge = document.createElement("span");
        badge.className = "badge " + (["Connected", "Completed"].includes(value) ?
          "good" : id === "active" ? "waiting" : "missed");
        badge.textContent = value;
        cell.append(badge);
      } else {
        cell.textContent = value;
      }
    });
  }
  box.replaceChildren(table);
}

function historyTable() {
  if (!data) return;
  const query = el("search").value.trim().toLowerCase();
  const direction = el("direction").value;
  const rows = data.history.filter(c => (!direction || direction === c.source) &&
    ["#" + c.id, route(c), c.started, c.status, c.destination].join(" ").toLowerCase().includes(query));
  const pages = Math.ceil(rows.length / limit) || 1;
  page = Math.min(page, pages);
  renderTable("history", rows.slice((page - 1) * limit, page * limit),
    data.history.length ? "No matching calls" : "No calls have ended since startup");
  el("results").textContent = rows.length + " of " + data.history.length + " recent calls";
  el("page").textContent = "Page " + page + " of " + pages;
  el("prev").disabled = page === 1;
  el("next").disabled = page === pages;
}

function activeTable() {
  if (!live) return;
  const delta = Math.floor((performance.now() - received) / 1000);
  renderTable("active", data.active.map(c => ({...c, elapsed: c.elapsed + delta,
    talk: c.talk === null ? null : c.talk + delta})), "No active calls");
}

async function refresh() {
  if (el("refresh").disabled) return;
  el("refresh").disabled = true;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch("/api/calls", {signal: controller.signal});
    if (!response.ok) throw Error();
    data = await response.json();
    received = performance.now();
    live = true;
    el("mode").textContent = data.mode === "private" ? "Localhost only" : "HAMNET";
    el("count").textContent = data.active.length + " / " + data.capacity;
    el("connected").textContent = data.active.filter(c => c.status === "Connected").length;
    const completed = data.history.filter(c => c.status === "Completed");
    el("completed").textContent = completed.length;
    el("average").textContent = completed.length ?
      duration(Math.round(completed.reduce((sum, c) => sum + c.talk, 0) / completed.length)) : "—";
    activeTable();
    historyTable();
    el("sync").className = "live";
    el("sync").textContent = "● Live · Updated " + new Date().toISOString().slice(11, 19) + " UTC";
  } catch {
    live = false;
    el("sync").className = "error";
    el("sync").textContent = "Connection lost · Data may be stale · Retrying…";
  } finally {
    clearTimeout(timeout);
    el("refresh").disabled = false;
  }
}

el("refresh").onclick = refresh;
el("prev").onclick = () => { page--; historyTable(); };
el("next").onclick = () => { page++; historyTable(); };
el("search").oninput = el("direction").onchange = () => { page = 1; historyTable(); };
refresh();
setInterval(refresh, 3000);
setInterval(activeTable, 1000);
