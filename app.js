"use strict";

const $ = (id) => document.getElementById(id);
const unavailable = "Unavailable";
const samples = [];
const openedFromFile = window.location.protocol === "file:";
const isGitHubPages = window.location.origin === "https://saraelkady-code.github.io";
let gaming = false;
let fetching = false;
let localMonitorConnected = false;
let refreshTimer = null;
let loopbackPermission = "prompt";

function bytes(value, speed = false) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return unavailable;
  const units = speed ? ["B/s", "KiB/s", "MiB/s", "GiB/s"] : ["B", "GiB", "TiB"];
  if (speed) {
    let index = 0;
    while (value >= 1024 && index < units.length - 1) { value /= 1024; index++; }
    return `${value >= 100 || index === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[index]}`;
  }
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MiB`;
  let index = 1;
  value /= 1024 ** 3;
  if (value >= 1024) { value /= 1024; index = 2; }
  return `${value.toFixed(1)} ${units[index]}`;
}

function setGauge(name, value) {
  const valid = typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 100;
  const label = $(name + "-value");
  label.replaceChildren();
  if (valid) {
    label.append(document.createTextNode(String(Math.round(value))));
    const unit = document.createElement("small");
    unit.textContent = "%";
    label.append(unit);
  } else {
    label.textContent = "—";
  }
  label.setAttribute("aria-label", valid ? `${name.toUpperCase()} usage ${value}%` : `${name.toUpperCase()} usage unavailable`);
  $(name + "-ring").style.strokeDasharray = `${valid ? value : 0} 100`;
  label.nextElementSibling.textContent = valid ? "UTILIZATION" : "UNAVAILABLE";
}

function setSpeed(id, value) {
  const target = $(id);
  target.replaceChildren();
  if (typeof value !== "number" || !Number.isFinite(value)) {
    target.textContent = unavailable;
    return;
  }
  const [number, unit] = bytes(value, true).split(" ");
  target.append(document.createTextNode(number + " "));
  const small = document.createElement("small");
  small.textContent = unit;
  target.append(small);
}

function setText(id, value) { $(id).textContent = value || unavailable; }

function icon(id, extraClass = "") {
  const box = document.createElement("span");
  box.className = `system-icon ${extraClass}`;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${id}`);
  svg.append(use);
  box.append(svg);
  return box;
}

function detail(label, value, iconName, color) {
  const card = document.createElement("article");
  card.className = "card detail-card";
  const body = document.createElement("div");
  const caption = document.createElement("span");
  caption.className = "detail-label";
  caption.textContent = label;
  const text = document.createElement("strong");
  text.className = "detail-value";
  text.textContent = value || unavailable;
  body.append(caption, text);
  card.append(icon(iconName, color), body);
  return card;
}

function renderHardware(data) {
  const hardware = data.hardware;
  const cpu = hardware?.cpu?.filter(Boolean).join(", ");
  const gpu = hardware?.gpu?.filter(Boolean).join(", ");
  const os = hardware?.os;
  const memory = data.installed_memory ? bytes(data.installed_memory) : null;
  setText("summary-cpu", cpu);
  setText("summary-gpu", gpu);
  setText("summary-os", os);
  setText("summary-ram", memory);
  setText("cpu-name-short", cpu);
  setText("gpu-name-short", gpu);
  $("hardware-list").replaceChildren(
    detail("PROCESSOR", cpu, "chip"),
    detail("GRAPHICS", gpu, "monitor", "purple"),
    detail("PHYSICAL MEMORY", memory, "memory", "teal"),
    detail("OPERATING SYSTEM", os, "monitor")
  );
}

function renderStorage(drives) {
  const list = $("storage-list");
  const cards = drives.map((drive) => {
    const card = document.createElement("article");
    card.className = "card storage-card";
    const title = document.createElement("div");
    title.className = "storage-title";
    const name = document.createElement("strong");
    name.textContent = drive.name;
    const percent = document.createElement("span");
    const usedPercent = drive.total > 0 && typeof drive.used === "number" ? drive.used / drive.total * 100 : null;
    percent.textContent = usedPercent === null ? unavailable : `${Math.round(usedPercent)}% used`;
    title.append(name, percent);
    const track = document.createElement("div");
    track.className = "progress-track";
    const fill = document.createElement("div");
    fill.className = "progress-fill";
    fill.style.width = `${usedPercent === null ? 0 : Math.min(100, Math.max(0, usedPercent))}%`;
    track.append(fill);
    const stats = document.createElement("div");
    stats.className = "storage-stats";
    for (const [label, value] of [["USED", drive.used], ["AVAILABLE", drive.free], ["TOTAL", drive.total]]) {
      const item = document.createElement("span");
      item.append(document.createTextNode(label + " "));
      const strong = document.createElement("strong");
      strong.textContent = bytes(value);
      item.append(strong);
      stats.append(item);
    }
    card.append(title, track, stats);
    return card;
  });
  if (!cards.length) {
    const empty = document.createElement("div");
    empty.className = "card empty-state";
    empty.textContent = "No accessible storage devices found.";
    cards.push(empty);
  }
  list.replaceChildren(...cards);
}

function renderDevices(hardware) {
  const list = $("device-list");
  const devices = hardware?.usb;
  if (!Array.isArray(devices)) {
    $("device-count").textContent = "UNAVAILABLE";
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "USB device information is unavailable.";
    list.replaceChildren(empty);
    return;
  }
  $("device-count").textContent = `${devices.length} ${devices.length === 1 ? "DEVICE" : "DEVICES"}`;
  if (!devices.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "No connected USB devices found.";
    list.replaceChildren(empty);
    return;
  }
  const rows = devices.map((device) => {
    const row = document.createElement("div");
    row.className = "device-row";
    const body = document.createElement("div");
    body.className = "device-name";
    const name = document.createElement("strong");
    name.textContent = device.Name || "Unnamed USB device";
    const sub = document.createElement("span");
    sub.textContent = "USB · Connection type and speed unavailable";
    const state = document.createElement("span");
    state.className = "device-state" + (device.Status === "OK" ? "" : " unknown");
    state.textContent = device.Status === "OK" ? "CONNECTED" : `STATUS: ${device.Status || unavailable}`;
    body.append(name, sub);
    row.append(icon("usb"), body, state);
    return row;
  });
  list.replaceChildren(...rows);
}

function renderGraph(value) {
  samples.push(typeof value === "number" && Number.isFinite(value) ? value : null);
  if (samples.length > 40) samples.shift();
  const max = Math.max(1, ...samples.filter((sample) => sample !== null));
  const step = 400 / 39;
  let path = "";
  let drawing = false;
  samples.forEach((sample, index) => {
    if (sample === null) { drawing = false; return; }
    const x = (400 - (samples.length - 1 - index) * step).toFixed(1);
    const y = (68 - sample / max * 55).toFixed(1);
    path += `${drawing ? "L" : "M"}${x} ${y} `;
    drawing = true;
  });
  $("graph-line").setAttribute("d", path);
  // Fill only continuous samples, never connect across unavailable readings.
  const continuous = samples.length > 1 && samples.every((sample) => sample !== null);
  const start = (400 - (samples.length - 1) * step).toFixed(1);
  $("graph-area").setAttribute("d", continuous ? `${path} L400 72 L${start} 72 Z` : "");
}

function render(data) {
  setGauge("cpu", data.cpu);
  setGauge("gpu", data.gpu);
  const ram = data.memory;
  $("ram-percent").textContent = ram && typeof ram.percent === "number" ? `${ram.percent}%` : "—";
  $("ram-bar").style.width = `${ram ? Math.max(0, Math.min(100, ram.percent)) : 0}%`;
  $("ram-used").textContent = ram ? `${bytes(ram.used)} used` : unavailable;
  $("ram-total").textContent = ram ? `${bytes(ram.total)} total` : "—";
  const network = data.network;
  setSpeed("download-speed", network?.download);
  setSpeed("upload-speed", network?.upload);
  const status = $("network-status");
  status.replaceChildren(document.createElement("i"), document.createTextNode(network ? (network.connected ? "ADAPTER ACTIVE" : "NO ACTIVE PHYSICAL ADAPTER") : "UNAVAILABLE"));
  status.classList.toggle("offline", !network?.connected);
  renderGraph(network?.download);
  renderHardware(data);
  renderStorage(data.drives || []);
  renderDevices(data.hardware);
  $("sidebar-status").textContent = data.updated ? "Monitoring live" : "Waiting for data";
}

async function refresh(connecting = false) {
  if (openedFromFile || (isGitHubPages && !connecting && !localMonitorConnected)) return;
  if (fetching) return;
  fetching = true;
  try {
    const request = isGitHubPages
      ? new Request("http://127.0.0.1:8765/api/status", {
        cache: "no-store",
        targetAddressSpace: "loopback"
      })
      : "/api/status";
    const response = await fetch(request, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    render(await response.json());
    if (isGitHubPages) {
      localMonitorConnected = true;
      $("github-monitor-notice").hidden = true;
      if (refreshTimer === null) refreshTimer = setInterval(refresh, 2000);
    }
    $("live-indicator").replaceChildren(document.createElement("i"), document.createTextNode(" LIVE MONITORING"));
    $("live-indicator").classList.remove("offline");
  } catch (error) {
    console.error("Could not update monitoring data:", error);
    $("sidebar-status").textContent = "Connection lost";
    $("live-indicator").replaceChildren(document.createElement("i"), document.createTextNode(" CONNECTION LOST"));
    $("live-indicator").classList.add("offline");
    $("network-status").replaceChildren(document.createElement("i"), document.createTextNode("UNAVAILABLE"));
    $("network-status").classList.add("offline");
    // Do not leave stale readings looking live when the local server is down.
    setGauge("cpu", null);
    setGauge("gpu", null);
    setSpeed("download-speed", null);
    setSpeed("upload-speed", null);
    $("ram-percent").textContent = "—";
    $("ram-used").textContent = unavailable;
    $("ram-total").textContent = "—";
    $("ram-bar").style.width = "0%";
    renderGraph(null);
    if (isGitHubPages) {
      localMonitorConnected = false;
      $("github-monitor-notice").hidden = false;
      $("github-monitor-message").textContent =
        "Could not connect. Start app.py on this PC, then retry. Your browser may ask permission for this site to connect to your local monitor.";
      $("connect-local-monitor").textContent = "Retry connection";
      $("sidebar-status").textContent = "Start app.py on this PC";
    }
  } finally {
    fetching = false;
  }
}

async function connectLocalMonitor() {
  const message = $("github-monitor-message");
  const button = $("connect-local-monitor");
  button.disabled = true;
  message.textContent = "Connecting to the monitor on this PC. Allow local network access if your browser asks.";
  try {
    if (loopbackPermission === "denied") {
      message.textContent = "Local access is blocked for this site. Allow loopback network access in your browser's site settings, then retry.";
      return;
    }
    await refresh(true);
  } finally {
    button.disabled = false;
  }
}

async function checkLoopbackPermission() {
  if (!navigator.permissions?.query) return;
  try {
    const permission = await navigator.permissions.query({ name: "loopback-network" });
    loopbackPermission = permission.state;
    permission.addEventListener("change", () => {
      loopbackPermission = permission.state;
      if (permission.state === "granted") refresh(true);
      if (permission.state === "denied") {
        $("github-monitor-message").textContent =
          "Local access is blocked for this site. Allow loopback network access in your browser's site settings, then retry.";
      }
    });
    if (permission.state === "granted") refresh(true);
    if (permission.state === "denied") {
      $("github-monitor-message").textContent =
        "Local access is blocked for this site. Allow loopback network access in your browser's site settings, then retry.";
    }
  } catch (error) {
    console.info("This browser does not expose loopback permission status; waiting for a connection click.", error);
  }
}

function showFileModeNotice() {
  if (!openedFromFile) return;
  render({ cpu: null, gpu: null, memory: null, network: null, hardware: null, installed_memory: null, drives: [] });
  $("local-file-notice").hidden = false;
  $("refresh-label").textContent = "LOCAL FILE · NO AUTO-REFRESH";
  $("performance-status").textContent = "NO LIVE DATA";
  $("sidebar-status").textContent = "Open app.py for live data";
  $("live-indicator").replaceChildren(document.createElement("i"), document.createTextNode(" LOCAL FILE · NO LIVE DATA"));
  $("live-indicator").classList.add("offline");
  $("network-status").replaceChildren(document.createElement("i"), document.createTextNode("LOCAL FILE"));
  $("network-status").classList.add("offline");
}

function showGitHubPagesNotice() {
  if (!isGitHubPages) return;
  render({ cpu: null, gpu: null, memory: null, network: null, hardware: null, installed_memory: null, drives: [] });
  $("github-monitor-notice").hidden = false;
  $("sidebar-status").textContent = "Connect your local monitor";
  $("live-indicator").replaceChildren(document.createElement("i"), document.createTextNode(" LOCAL MONITOR REQUIRED"));
  $("live-indicator").classList.add("offline");
  $("performance-status").textContent = "CONNECT TO YOUR PC";
  $("refresh-label").textContent = "YOUR PC · LIVE READINGS";
}

function navigate() {
  const requested = location.hash.slice(1) || "overview";
  const page = ["overview", "hardware", "devices", "settings"].includes(requested) ? requested : "overview";
  document.querySelectorAll(".page").forEach((section) => { section.hidden = section.id !== `page-${page}`; });
  document.querySelectorAll(".nav-link").forEach((link) => {
    const active = link.dataset.page === page;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  $("breadcrumb").textContent = page.toUpperCase();
  window.scrollTo(0, 0);
}

function setGaming(enabled) {
  gaming = enabled;
  document.body.classList.toggle("gaming", enabled);
  $("gaming-toggle").setAttribute("aria-pressed", String(enabled));
  $("settings-gaming-toggle").setAttribute("aria-checked", String(enabled));
  try { localStorage.setItem("overview-gaming", String(enabled)); }
  catch (error) { console.warn("Could not save gaming mode preference:", error); }
}

try { gaming = localStorage.getItem("overview-gaming") === "true"; }
catch (error) { console.warn("Could not load gaming mode preference:", error); }
setGaming(gaming);
$("gaming-toggle").addEventListener("click", () => setGaming(!gaming));
$("settings-gaming-toggle").addEventListener("click", () => setGaming(!gaming));
window.addEventListener("hashchange", navigate);
$("date").textContent = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(new Date()).toUpperCase();
$("year").textContent = new Date().getFullYear();
navigate();
if (isGitHubPages) {
  $("connect-local-monitor").addEventListener("click", connectLocalMonitor);
  showGitHubPagesNotice();
  checkLoopbackPermission();
} else if (openedFromFile) {
  showFileModeNotice();
} else {
  refresh();
  setInterval(refresh, 2000);
}
