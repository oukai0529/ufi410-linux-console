// UFI-Manager Frontend SPA — Shadcn UI / Vercel Geist Visual Edition
// Zero external frameworks/CDN, 100% compatible with existing UFI-Manager backend APIs.
const TAB_TITLES = {
  dash: "仪表盘",
  cell: "移动网络 & 流量监控",
  sms: "短信收发中心",
  calls: "来电自动拒接 & 记录",
  fwd: "智能转发引擎",
  euicc: "eUICC 白卡 eSIM 切换",
  wifi: "WiFi 热点 & 上级联网",
  dns: "DNS 去广告 & 防污染中心",
  sub: "多机场代理订阅清洗中心",
  checkin: "每日自动签到（B站 & 贴吧）",
  intel: "每日行情监控 & AI 科技前沿简报",
  term: "AI Agent (Codex) & 远程终端",
  sys: "极客工具箱 & 系统维护",
};

let currentTab = "dash";
let lastDash = null;
let cachedChannels = [];
let cachedRules = [];
let termCwd = "/root";
let termHistory = [];
let termHistIdx = -1;

function toast(msg, type = "ok") {
  const wrap = document.getElementById("toast");
  const el = document.createElement("div");
  el.className = `toast-msg ${type === "err" ? "err" : "ok"}`;
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

function fmtBytes(b) {
  b = Number(b || 0);
  if (b < 1024) return `${b} B`;
  if (b < 1048576) return `${(b / 1024).toFixed(1)} KB`;
  if (b < 1073741824) return `${(b / 1048576).toFixed(2)} MB`;
  return `${(b / 1073741824).toFixed(2)} GB`;
}

function fmtTime(ts) {
  if (!ts) return "-";
  const d = new Date(ts * 1000);
  return d.toLocaleString("zh-CN", { hour12: false });
}

function fmtUptime(sec) {
  sec = Number(sec || 0);
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return `${d > 0 ? d + "天 " : ""}${h}小时 ${m}分`;
}

function copyText(t) {
  if (!t || t === "--") return;
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(t).then(() => toast(`已复制: ${t}`)).catch(() => fallbackCopy(t));
  } else {
    fallbackCopy(t);
  }
}

function fallbackCopy(t) {
  const ta = document.createElement("textarea");
  ta.value = t;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand("copy"); toast(`已复制: ${t}`); } catch { toast(t); }
  ta.remove();
}

function copyById(id) {
  const v = document.getElementById(id)?.textContent?.trim();
  if (v && v !== "--") copyText(v);
}

function togglePassVis(id) {
  const el = document.getElementById(id);
  if (el) el.type = el.type === "password" ? "text" : "password";
}

function toggleDrawer(open) {
  const bg = document.getElementById("drawerBg");
  const sb = document.getElementById("sidebar");
  if (!bg || !sb) return;
  bg.classList.toggle("show", !!open);
  sb.classList.toggle("open", !!open);
}

async function api(url, opts = {}) {
  const init = {
    method: opts.method || "GET",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    credentials: "same-origin",
  };
  if (opts.body !== undefined) init.body = JSON.stringify(opts.body);
  const r = await fetch(url, init);
  if (r.status === 401) {
    document.getElementById("loginModal").classList.add("show");
    throw new Error("请先登录");
  }
  const j = await r.json();
  if (!j.ok) throw new Error(j.message || "操作失败");
  return j;
}

async function postAction(url, body, pendingMsg) {
  try {
    if (pendingMsg) toast(pendingMsg);
    const res = await api(url, { method: "POST", body });
    toast(res.message || "执行成功");
    refreshCurrent();
  } catch (e) {
    toast(e.message, "err");
  }
}

// Astronomical Sunrise / Sunset Theme Engine (auto | light | dark)
function calcSunMinutes(date = new Date()) {
  // Day of year (1..366)
  const start = new Date(date.getFullYear(), 0, 0);
  const doy = Math.floor((date - start) / 86400000);
  // Estimate latitude/longitude from timezone (defaults to ~38°N 116.8°E for UTC+8 China)
  const tzOffsetHours = -date.getTimezoneOffset() / 60;
  const lat = Math.abs(tzOffsetHours - 8) < 0.5 ? 38.0 : 35.0;
  const lon = Math.abs(tzOffsetHours - 8) < 0.5 ? 116.8 : tzOffsetHours * 15.0;
  const rad = Math.PI / 180;
  // NOAA solar declination & equation of time
  const gamma = (2 * Math.PI / 365) * (doy - 1);
  const eqtime = 229.18 * (0.000075 + 0.001868 * Math.cos(gamma) - 0.032077 * Math.sin(gamma)
    - 0.014615 * Math.cos(2 * gamma) - 0.040849 * Math.sin(2 * gamma));
  const decl = 0.006918 - 0.399912 * Math.cos(gamma) + 0.070257 * Math.sin(gamma)
    - 0.006758 * Math.cos(2 * gamma) + 0.000907 * Math.sin(2 * gamma)
    - 0.002697 * Math.cos(3 * gamma) + 0.00148 * Math.sin(3 * gamma);
  const cosHa = (Math.cos(90.833 * rad) / (Math.cos(lat * rad) * Math.cos(decl)))
    - Math.tan(lat * rad) * Math.tan(decl);
  const clamped = Math.max(-1, Math.min(1, cosHa));
  const haDeg = Math.acos(clamped) / rad;
  const tzMin = tzOffsetHours * 60;
  const sunrise = Math.round(720 - 4 * (lon + haDeg) - eqtime + tzMin);
  const sunset = Math.round(720 - 4 * (lon - haDeg) - eqtime + tzMin);
  return { sunrise, sunset };
}

function fmtHM(totalMin) {
  const m = ((totalMin % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

let _sunThemeTimer = null;

function scheduleSunTheme() {
  if (_sunThemeTimer) { clearTimeout(_sunThemeTimer); _sunThemeTimer = null; }
  if ((localStorage.getItem("ufi_theme_mode") || "auto") !== "auto") return;
  const now = new Date();
  const sun = calcSunMinutes(now);
  const nowSec = now.getHours() * 3600 + now.getMinutes() * 60 + now.getSeconds();
  let nextMin;
  if (nowSec < sun.sunrise * 60) {
    nextMin = sun.sunrise;
  } else if (nowSec < sun.sunset * 60) {
    nextMin = sun.sunset;
  } else {
    const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 12, 0, 0);
    nextMin = 1440 + calcSunMinutes(tomorrow).sunrise;
  }
  const delayMs = Math.max(5000, (nextMin * 60 - nowSec + 5) * 1000);
  _sunThemeTimer = setTimeout(() => applyTheme("auto", false), delayMs);
}

function applyTheme(mode, notify = false) {
  const m = ["auto", "light", "dark"].includes(mode) ? mode : "auto";
  localStorage.setItem("ufi_theme_mode", m);
  const now = new Date();
  const sun = calcSunMinutes(now);
  const nowMin = now.getHours() * 60 + now.getMinutes();
  const isDay = nowMin >= sun.sunrise && nowMin < sun.sunset;
  const resolved = m === "auto" ? (isDay ? "light" : "dark") : m;
  document.documentElement.setAttribute("data-theme", resolved);
  // Explicitly declare color-scheme + theme-color to opt out of mobile browser Force-Dark (gray inversion)
  document.documentElement.style.colorScheme = resolved === "light" ? "only light" : "dark";
  const metaCS = document.getElementById("metaColorScheme");
  if (metaCS) metaCS.setAttribute("content", resolved === "light" ? "only light" : "dark");
  const metaTC = document.getElementById("metaThemeColor");
  if (metaTC) metaTC.setAttribute("content", resolved === "light" ? "#ffffff" : "#000000");

  const icoId = m === "auto" ? "#i-sunrise" : (resolved === "light" ? "#i-sun" : "#i-moon");
  const label = m === "auto"
    ? `自动·${resolved === "light" ? "亮" : "暗"}`
    : (resolved === "light" ? "明亮" : "黑暗");
  const tip = m === "auto"
    ? `主题：自动跟随日出日落（今日 ${fmtHM(sun.sunrise)}–${fmtHM(sun.sunset)}，当前${resolved === "light" ? "明亮" : "黑暗"}）`
    : `主题：手动${resolved === "light" ? "明亮" : "黑暗"}模式（点击切换）`;

  const sideIco = document.getElementById("sideThemeIco");
  const topIco = document.getElementById("topThemeIco");
  const sideTxt = document.getElementById("sideThemeTxt");
  const topBtn = document.getElementById("btnTopTheme");
  const sideBtn = document.getElementById("btnSideTheme");
  if (sideIco) sideIco.innerHTML = `<use href="${icoId}"/>`;
  if (topIco) topIco.innerHTML = `<use href="${icoId}"/>`;
  if (sideTxt) sideTxt.textContent = label;
  if (topBtn) topBtn.title = tip;
  if (sideBtn) sideBtn.title = tip;
  scheduleSunTheme();
  if (notify) toast(tip);
}

function toggleTheme() {
  const cur = localStorage.getItem("ufi_theme_mode") || "auto";
  const next = cur === "auto" ? "light" : (cur === "light" ? "dark" : "auto");
  applyTheme(next, true);
}

async function doLogin() {
  try {
    const username = document.getElementById("loginUser").value.trim();
    const password = document.getElementById("loginPass").value;
    await api("/api/auth/login", { method: "POST", body: { username, password } });
    document.getElementById("loginModal").classList.remove("show");
    toast("登录成功");
    refreshCurrent();
  } catch (e) {
    toast(e.message, "err");
  }
}

async function logout() {
  try { await api("/api/auth/logout", { method: "POST" }); } catch {}
  document.getElementById("loginModal").classList.add("show");
}

// Navigation
function switchTab(tab) {
  currentTab = tab;
  toggleDrawer(false);
  document.getElementById("pageTitle").textContent = TAB_TITLES[tab] || tab;
  document.querySelectorAll(".section").forEach(s => s.classList.toggle("active", s.id === `tab-${tab}`));
  document.querySelectorAll("[data-tab]").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  refreshCurrent();
}

function refreshCurrent() {
  if (currentTab === "dash") { loadDashboard(); loadDashRuntime(); }
  else if (currentTab === "cell") { loadDashboard(); loadApns(); loadTraffic(); }
  else if (currentTab === "sms") loadSms();
  else if (currentTab === "calls") loadCalls();
  else if (currentTab === "fwd") { loadChannels(); loadRules(); loadQueue(); }
  else if (currentTab === "euicc") loadEuicc();
  else if (currentTab === "wifi") loadWifi();
  else if (currentTab === "dns") loadDns();
  else if (currentTab === "sub") loadSubclean();
  else if (currentTab === "checkin") loadCheckin();
  else if (currentTab === "intel") loadIntel();
  else if (currentTab === "term") { loadAgent(); }
  else if (currentTab === "sys") loadDashboard();
}

function setMeter(id, pct, tone) {
  const el = document.getElementById(id);
  if (!el) return;
  const clamped = Math.max(0, Math.min(100, Number(pct || 0)));
  el.style.width = `${clamped}%`;
  el.className = tone ? `bar-${tone}` : "";
}

function updateSignalBars(pct) {
  const wrap = document.getElementById("dSigBars");
  if (!wrap) return;
  const p = Number(pct || 0);
  const lit = p <= 0 ? 0 : Math.min(5, Math.ceil(p / 20));
  wrap.className = `sig-bars ${p >= 50 ? "" : (p >= 25 ? "weak" : "bad")}`;
  wrap.querySelectorAll("i").forEach((bar, idx) => bar.classList.toggle("on", idx < lit));
}

// 1. Dashboard
async function loadDashboard() {
  try {
    const { data } = await api("/api/dashboard");
    lastDash = data;
    const m = data.modem || {};
    const w = data.wifi || {};
    const s = data.system || {};
    const cfg = data.settings || {};

    const devName = cfg.device_name || "UFI103S-410";
    document.getElementById("brandName").textContent = devName;

    const simOff = !!(m.sim_radio_disabled || cfg.sim_radio_disabled);
    const slotLabel = {
      absent: "外置卡槽未检测到卡",
      "no-atr-received": "外置卡未应答",
      "possibly-removed": "请检查外置卡接触",
      "power-down": "外置卡已掉电",
      locked: "SIM 需要解锁",
      initializing: "正在初始化 SIM",
      ready: "卡已就绪，等待基带识别",
    }[m.slot1_state];
    const missingLabel = m.state === "no-modem" ? "未检测到基带"
      : m.state === "initializing" ? "正在初始化 SIM"
      : m.state === "locked" ? "SIM 需要解锁" : slotLabel || "卡槽状态未知";
    const opName = simOff ? "SIM 开关已关闭" : m.state === "locked" ? missingLabel : m.sim?.present ? (m.operator_name || "搜网中") : missingLabel;
    const regOk = !simOff && ["home", "roaming"].includes(m.registration_state);
    const dotCls = simOff ? "warn" : (regOk ? "" : (m.sim?.present ? "warn" : "danger"));
    document.getElementById("brandDot").className = `status-dot ${dotCls}`;
    document.getElementById("topOperator").innerHTML = `<span class="status-dot ${dotCls}"></span>${esc(opName)}`;
    document.getElementById("topSignal").textContent = simOff ? "信号 --" : `信号 ${m.signal_percent ?? "--"}%`;

    const topTempEl = document.getElementById("topTemp");
    if (s.cpu_temp_c != null) {
      const tMax = Math.max(s.cpu_temp_c, s.modem_temp_c ?? s.cpu_temp_c);
      topTempEl.className = `pill hide-mobile ${tMax >= 72 ? "danger" : (tMax >= 62 ? "warn" : "")}`;
      topTempEl.textContent = s.modem_temp_c != null
        ? `CPU ${s.cpu_temp_c}°C · 基带 ${s.modem_temp_c}°C`
        : `CPU ${s.cpu_temp_c}°C`;
    } else {
      topTempEl.textContent = `CPU ${s.cpu_cur_mhz ?? "--"} MHz`;
    }

    // SIM Power-off Banner & Roam Banner
    const simOffBanner = document.getElementById("simOffBanner");
    if (simOffBanner) simOffBanner.style.display = simOff ? "flex" : "none";
    const rb = document.getElementById("roamBanner");
    if (!simOff && m.is_roaming) {
      rb.style.display = "flex";
      document.getElementById("roamBannerText").textContent =
        `运营商 ${opName} (${m.operator_code || "-"})。${m.roam_guard_active ? "防漫游硬锁已阻断蜂窝数据，可放心收发短信。" : "注意：防漫游锁已关闭，移动数据可能产生漫游费用！"}`;
      const badge = document.getElementById("roamGuardBadge");
      badge.className = `pill ${m.roam_guard_active ? "ok" : "danger"}`;
      badge.textContent = m.roam_guard_active ? "防漫游硬锁生效" : "漫游数据未锁定";
    } else {
      rb.style.display = "none";
    }

    // KPI cards
    document.getElementById("dOp").textContent = opName;
    document.getElementById("dReg").textContent = simOff
      ? "已设置关闭蜂窝射频"
      : `${m.state || "-"} · ${m.registration_state || "-"} · ${m.access_tech || "-"}`;
    document.getElementById("dSig").textContent = `${m.signal_percent ?? 0}%`;
    updateSignalBars(m.signal_percent);
    const sd = m.signal_detail || {};
    const rf = m.rf_band || {};
    document.getElementById("dSigDetail").textContent =
      `RSRP ${sd.rsrp ?? "--"} dBm · SINR ${sd.snr ?? "--"} dB · ${rf.band || "-"}`;
    document.getElementById("dTraffic").textContent = `${data.traffic_month_mb ?? 0} MB`;
    const wwanSpd = data.speeds?.wwan0 || data.speeds?.rmnet_data0 || { rx_bps: 0, tx_bps: 0 };
    document.getElementById("dSpeed").textContent =
      `↓${fmtBytes(wwanSpd.rx_bps)}/s · ↑${fmtBytes(wwanSpd.tx_bps)}/s`;
    document.getElementById("dCounts").textContent = `${data.counts?.sms_in ?? 0} / ${data.counts?.calls ?? 0}`;
    document.getElementById("dQueue").textContent =
      `待发 ${data.counts?.queue_pending ?? 0} · 已发 ${data.counts?.queue_sent ?? 0} · 失败 ${data.counts?.queue_failed ?? 0}`;

    // Switches
    const swSim = document.getElementById("swSimPower");
    if (swSim && !swSim.disabled) swSim.checked = !simOff;
    const simHint = document.getElementById("dSimPowerHint");
    if (simHint) {
      simHint.textContent = simOff
        ? "已设置关闭，收短信前请重新开启蜂窝射频"
        : ["absent", "no-atr-received", "possibly-removed"].includes(m.slot1_state)
          ? "请勿反复开关。断电后检查卡片方向、卡套和触点。"
          : "关闭时注销网络并进入低功耗，重启保持关闭";
    }
    document.getElementById("swRoamGuard").checked = !!cfg.roam_guard_enabled;
    document.getElementById("swMobileData").checked = !!cfg.mobile_data_enabled;
    document.getElementById("swCallReject").checked = !!cfg.call_auto_reject;
    document.getElementById("dBearerIp").textContent = m.bearer?.connected
      ? `已连接 (${m.bearer.interface || "wwan0"}: ${m.bearer.ipv4?.address || "IPv6"})`
      : (cfg.mobile_data_enabled ? "已开启，等待驻网/自动拨号..." : "当前未开启移动数据拨号");

    // Modem KV
    document.getElementById("dImei").textContent = m.imei || "--";
    document.getElementById("dOwnNum").textContent = (m.own_numbers && m.own_numbers.length) ? m.own_numbers.join(", ") : "--";
    document.getElementById("dIccid").textContent = m.sim?.iccid || "--";
    document.getElementById("dImsi").textContent = `${m.sim?.imsi || "--"} / ${m.operator_code || "--"}`;
    const lockLabel = m.band_lock && m.band_lock !== "all" ? ` [锁 ${m.band_lock.toUpperCase()}]` : "";
    document.getElementById("dTech").textContent = `${m.access_tech || "--"} · ${rf.band || "--"} (Ch ${rf.channel || "--"})${lockLabel}`;
    document.getElementById("dRf").textContent =
      `RSRP ${sd.rsrp ?? "--"} / RSRQ ${sd.rsrq ?? "--"} / RSSI ${sd.rssi ?? "--"}`;

    // Net KV
    const netBadge = document.getElementById("dNetMode");
    const isSta = w.network_mode === "ap_sta" && w.sta?.connected;
    netBadge.className = `pill ${isSta ? "ok" : ""}`;
    netBadge.textContent = w.network_mode === "ap_sta"
      ? (w.sta?.connected ? "智能 STA 联网" : "智能热点回退")
      : "纯 4G 热点模式";
    document.getElementById("dApInfo").textContent = w.ap_iface
      ? `${w.ap_ssid || "--"} (${w.ap_ip || "--"} / Ch ${w.ap_channel || "--"})`
      : `${w.ap_ssid || "--"} (STA 占用 · 访问 http://ufi.local)`;
    document.getElementById("dStaInfo").textContent = w.sta?.connected
      ? `${w.sta.ssid} (${w.sta.ip}, ${w.sta.rssi_dbm ?? "--"} dBm)`
      : "未连接上级 WiFi";
    document.getElementById("dWan").textContent = w.wan_iface || "离线（仅本地管理）";
    document.getElementById("dUsbIp").textContent = w.usb_ip || "192.168.69.1";
    document.getElementById("dClients").textContent = `${(w.clients || []).length} 台`;

    // System Health + Visual Progress Meters
    document.getElementById("dTime").textContent = `${s.time_now || "--"} ${s.clock_synced ? "[已校时]" : "[待校时]"}`;
    document.getElementById("dUptime").textContent = `${fmtUptime(s.uptime_sec)} · 负载 ${(s.load_avg || []).join(" ")}`;
    const tParts = [];
    if (s.cpu_temp_c != null) tParts.push(`CPU ${s.cpu_temp_c}°C`);
    if (s.modem_temp_c != null) tParts.push(`基带 ${s.modem_temp_c}°C`);
    document.getElementById("dTempDetail").textContent = tParts.length ? tParts.join(" · ") : "--";
    const tPeak = s.soc_max_temp_c ?? s.cpu_temp_c ?? 0;
    const tPct = tPeak > 0 ? Math.min(100, Math.max(8, ((tPeak - 20) / 70) * 100)) : 0;
    setMeter("barTemp", tPct, tPeak >= 72 ? "danger" : (tPeak >= 62 ? "warn" : "ok"));

    document.getElementById("dCpu").textContent = `${s.cpu_cur_mhz ?? "--"}/${s.cpu_max_mhz ?? "--"} MHz (${s.cpu_governor || "-"}${cfg.smart_thermal_enabled ? " · 智能温控" : ""})`;
    document.getElementById("dMem").textContent = `${s.mem_used_mb}/${s.mem_total_mb} MB (${s.mem_pct}%) · ZRAM ${s.swap_used_mb}/${s.swap_total_mb} MB`;
    setMeter("barMem", s.mem_pct, s.mem_pct >= 85 ? "danger" : (s.mem_pct >= 70 ? "warn" : "info"));

    document.getElementById("dDisk").textContent = `${s.disk_used_mb}/${s.disk_total_mb} MB (余 ${s.disk_free_mb} MB)`;
    setMeter("barDisk", s.disk_pct, s.disk_pct >= 85 ? "danger" : (s.disk_pct >= 70 ? "warn" : "ok"));

    // Populate system & cellular form defaults
    document.getElementById("selPrefMode").value = cfg.preferred_mode || "auto";
    document.getElementById("selBandLock").value = cfg.lte_band_lock || "all";
    document.getElementById("txtBlockedIccids").value = (cfg.roam_guard_blocked_iccids || []).join("\n");
    document.getElementById("inDevName").value = devName;
    document.getElementById("selCpuGov").value = cfg.cpu_governor || "schedutil";
    document.getElementById("selCpuFreq").value = String(cfg.cpu_max_freq_khz || 800000);
    const ledVal = cfg.led_mode === "auto" ? "smart" : (cfg.led_mode || "smart");
    document.getElementById("selLedMode").value = ledVal;
    const elNightChk = document.getElementById("chkLedNightOff");
    if (elNightChk) elNightChk.checked = !!cfg.led_night_off_enabled;
    const elNS = document.getElementById("inLedNightStart");
    if (elNS) elNS.value = cfg.led_night_start || "23:30";
    const elNE = document.getElementById("inLedNightEnd");
    if (elNE) elNE.value = cfg.led_night_end || "07:00";
    const ledSt = data.led_status || {};
    const ledBadge = document.getElementById("sysLedBadge");
    if (ledBadge && ledSt.label) {
      const hex = ledSt.hex || "#10b981";
      ledBadge.innerHTML = `<span class="led-dot" style="background:${hex};color:${hex}"></span>${esc(ledSt.label)}`;
    }
    document.getElementById("inCronReboot").value = cfg.auto_reboot_cron || "";
    document.getElementById("inHbHours").value = cfg.heartbeat_interval_hours || 24;
    document.getElementById("chkSmartThermal").checked = cfg.smart_thermal_enabled !== false;
    document.getElementById("chkWatchdog").checked = cfg.watchdog_enabled !== false;
    document.getElementById("chkBootNotify").checked = !!cfg.boot_notify_enabled;
    document.getElementById("chkHbEnabled").checked = !!cfg.heartbeat_enabled;
    document.getElementById("chkAutoDelSms").checked = !!cfg.sms_auto_delete_modem;
    document.getElementById("inSmsKeep").value = cfg.sms_max_keep || 500;
    document.getElementById("inCallKeep").value = cfg.call_max_keep || 300;
    document.getElementById("inQueueKeep").value = cfg.queue_max_keep || 300;
    document.getElementById("inTrafDays").value = cfg.traffic_keep_days || 90;
  } catch (e) {
    if (e.message !== "请先登录") toast(e.message, "err");
  }
}

async function onResetModem(hard) {
  const buttons = Array.from(document.querySelectorAll("[data-modem-reset]"));
  if (buttons.some(button => button.disabled)) return;
  if (hard && !confirm("将重启蜂窝基带，暂时中断蜂窝服务。确认继续？")) return;
  buttons.forEach(button => { button.disabled = true; });
  try {
    await postAction("/api/cellular/reset", { hard }, hard ? "正在重启蜂窝基带…" : "正在重新检测 SIM…");
  } finally {
    buttons.forEach(button => { button.disabled = false; });
    loadDashboard();
  }
}

async function onToggleSimPower(enabled) {
  const sw = document.getElementById("swSimPower");
  if (sw?.disabled) return;
  if (sw) sw.disabled = true;
  try {
    toast(enabled
      ? "正在开启蜂窝射频并核对外置卡槽…"
      : "正在注销网络并检查射频状态…");
    const res = await api("/api/cellular/sim-power", { method: "POST", body: { enabled: !!enabled } });
    toast(res.message);
  } catch (e) {
    toast(e.message, "err");
  } finally {
    if (sw) sw.disabled = false;
    loadDashboard();
  }
}
async function onToggleRoamGuard(enabled) {
  await postAction("/api/cellular/roam-guard", { enabled }, enabled ? "正在启用漫游防扣费硬锁..." : "已关闭漫游保护（注意资费）");
}
async function onToggleMobileData(enabled) {
  try {
    toast(enabled ? "正在拨号连接移动数据..." : "正在断开移动数据...");
    const res = await api("/api/cellular/data", { method: "POST", body: { enabled } });
    toast(res.message);
  } catch (e) {
    toast(e.message, "err");
  } finally {
    loadDashboard();
  }
}
async function onQuickCallReject(enabled) {
  await postAction("/api/calls/config", {
    auto_reject: enabled,
    delay_ms: lastDash?.settings?.call_reject_delay_ms ?? 500,
    whitelist: lastDash?.settings?.call_whitelist ?? [],
  });
}

// 2. Cellular, Band Lock, USSD, APN & Traffic
async function applyPrefMode() {
  const mode = document.getElementById("selPrefMode").value;
  await postAction("/api/cellular/mode", { mode }, "正在切换网络制式...");
}
async function applyBandLock() {
  const preset = document.getElementById("selBandLock").value;
  await postAction("/api/cellular/bands", { preset }, "正在应用频段锁定策略...");
}
function quickUssd(code) {
  document.getElementById("inUssdCode").value = code;
  sendUssd();
}
async function sendUssd() {
  const code = document.getElementById("inUssdCode").value.trim();
  const box = document.getElementById("ussdOut");
  if (!code) return toast("请输入 USSD 代码", "err");
  box.textContent = `正在发送 USSD [${code}]，请稍候 (约 3-15 秒)...`;
  try {
    const { data } = await api("/api/cellular/ussd", { method: "POST", body: { code } });
    box.textContent = data.output || "已执行";
  } catch (e) {
    box.textContent = `USSD 返回: ${e.message}`;
  }
}
async function cancelUssd() {
  try {
    await api("/api/cellular/ussd", { method: "POST", body: { cancel: true } });
    document.getElementById("ussdOut").textContent = "已结束 USSD 会话";
  } catch (e) {
    toast(e.message, "err");
  }
}
async function saveRoamBlocklist() {
  const lines = document.getElementById("txtBlockedIccids").value.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  await postAction("/api/cellular/roam-guard", {
    enabled: document.getElementById("swRoamGuard").checked,
    blocked_iccids: lines,
  });
}
function addCurrentIccidToBlocklist() {
  const iccid = lastDash?.modem?.sim?.iccid;
  if (!iccid) return toast("当前未读取到 SIM ICCID", "err");
  const ta = document.getElementById("txtBlockedIccids");
  const set = new Set(ta.value.split(/\r?\n/).map(x => x.trim()).filter(Boolean));
  set.add(iccid);
  ta.value = [...set].join("\n");
  saveRoamBlocklist();
}
async function scanOperators() {
  const btn = document.getElementById("btnScanOp");
  btn.disabled = true; btn.textContent = "扫描中(约30s)...";
  try {
    const { data } = await api("/api/cellular/scan", { method: "POST" });
    const box = document.getElementById("opScanList");
    if (!data || !data.length) {
      box.innerHTML = `<div class="stat-sub">未扫描到可用网络</div>`;
    } else {
      box.innerHTML = data.map(n => `
        <div class="list-item row-between">
          <div>
            <b>${esc(n["operator-long"] || n["operator-short"] || n["operator-code"])}</b>
            <div class="stat-sub mono">PLMN ${esc(n["operator-code"])} · ${esc(n["access-technology"])} · ${esc(n.availability)}</div>
          </div>
          <button class="btn btn-sm btn-primary" onclick="registerOp('${esc(n["operator-code"])}')">手动注册</button>
        </div>
      `).join("");
    }
  } catch (e) {
    toast(e.message, "err");
  } finally {
    btn.disabled = false; btn.textContent = "扫描运营商";
  }
}
async function registerOp(code) {
  await postAction("/api/cellular/register", { code }, `正在向 ${code} 注册网络...`);
}

async function loadApns() {
  try {
    const { data } = await api("/api/apns");
    document.getElementById("apnTable").innerHTML = data.map(a => `
      <tr>
        <td><b>${esc(a.name)}</b></td>
        <td><code>${esc(a.apn)}</code></td>
        <td><span class="pill pill-sq">${esc(a.ip_type)}</span></td>
        <td class="mono">${esc(a.mcc_mnc || "-")}</td>
        <td>${a.is_active ? '<span class="pill ok">当前启用</span>' : '<span class="pill">备用</span>'}</td>
        <td class="row">
          <button class="btn btn-sm btn-primary" onclick="postAction('/api/apns/${a.id}/activate', {})">启用</button>
          <button class="btn btn-sm btn-danger" onclick="delItem('/api/apns/${a.id}', loadApns)">删除</button>
        </td>
      </tr>
    `).join("");
  } catch {}
}
function openApnForm() {
  const box = document.getElementById("apnFormBox");
  box.style.display = box.style.display === "none" ? "block" : "none";
}
async function saveApn() {
  await postAction("/api/apns", {
    name: document.getElementById("apnName").value.trim(),
    apn: document.getElementById("apnApn").value.trim(),
    username: document.getElementById("apnUser").value.trim(),
    password: document.getElementById("apnPass").value,
    ip_type: document.getElementById("apnIp").value,
    mcc_mnc: document.getElementById("apnMcc").value.trim(),
  });
  document.getElementById("apnFormBox").style.display = "none";
  loadApns();
}

function renderTrafficChart(daily) {
  const box = document.getElementById("trafficChart");
  if (!box) return;
  if (!daily || !daily.length) {
    box.innerHTML = `<div class="stat-sub" style="padding:18px 0;text-align:center">暂无蜂窝流量统计数据</div>`;
    return;
  }
  // Aggregate by day (ascending, last 14 active days)
  const byDay = {};
  for (const r of daily) {
    if (!byDay[r.day]) byDay[r.day] = { day: r.day, rx: 0, tx: 0 };
    byDay[r.day].rx += Number(r.rx_bytes || 0);
    byDay[r.day].tx += Number(r.tx_bytes || 0);
  }
  const pts = Object.values(byDay).sort((a, b) => a.day.localeCompare(b.day)).slice(-14);
  const maxTot = Math.max(1024, ...pts.map(p => p.rx + p.tx));
  const W = 680, H = 128, padB = 22, padT = 8, plotH = H - padB - padT;
  const step = W / Math.max(pts.length, 1);
  const barW = Math.min(34, Math.max(10, step * 0.56));

  const bars = pts.map((p, i) => {
    const cx = i * step + step / 2;
    const x = cx - barW / 2;
    const rxH = (p.rx / maxTot) * plotH;
    const txH = (p.tx / maxTot) * plotH;
    const rxY = padT + plotH - rxH;
    const txY = rxY - txH;
    const lbl = p.day.slice(5);
    const tip = `${p.day}\n下载 RX: ${fmtBytes(p.rx)}\n上传 TX: ${fmtBytes(p.tx)}\n合计: ${fmtBytes(p.rx + p.tx)}`;
    return `
      <g>
        <title>${esc(tip)}</title>
        <rect x="${x.toFixed(1)}" y="${txY.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(txH, txH > 0 ? 1.5 : 0).toFixed(1)}" rx="2" fill="var(--subtle)" />
        <rect x="${x.toFixed(1)}" y="${rxY.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(rxH, rxH > 0 ? 1.5 : 0).toFixed(1)}" rx="2" fill="var(--text)" />
        <text x="${cx.toFixed(1)}" y="${H - 5}" text-anchor="middle" fill="var(--muted)" font-size="10" font-family="var(--font-mono)">${esc(lbl)}</text>
      </g>
    `;
  }).join("");

  box.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" style="display:block;overflow:visible">
      <line x1="0" y1="${padT + plotH}" x2="${W}" y2="${padT + plotH}" stroke="var(--border)" stroke-width="1"/>
      <line x1="0" y1="${padT + plotH / 2}" x2="${W}" y2="${padT + plotH / 2}" stroke="var(--border-subtle)" stroke-dasharray="3 3" stroke-width="1"/>
      ${bars}
    </svg>
  `;
}

async function loadTraffic() {
  try {
    const { data } = await api("/api/traffic");
    document.getElementById("inTrafficLimit").value = data.limit_mb || 0;
    document.getElementById("chkTrafficCut").checked = !!data.auto_cut;
    renderTrafficChart(data.daily || []);
    document.getElementById("trafficTable").innerHTML = (data.daily || []).map(r => `
      <tr>
        <td class="mono">${esc(r.day)}</td>
        <td><code>${esc(r.sim_iccid)}</code></td>
        <td class="mono">${esc(r.iface)}</td>
        <td class="mono">${fmtBytes(r.rx_bytes)}</td>
        <td class="mono">${fmtBytes(r.tx_bytes)}</td>
        <td class="mono"><b>${fmtBytes(r.rx_bytes + r.tx_bytes)}</b></td>
      </tr>
    `).join("") || `<tr><td colspan="6" class="stat-sub" style="text-align:center;padding:16px">暂无蜂窝流量记录</td></tr>`;
  } catch {}
}
async function saveTrafficConfig() {
  await postAction("/api/traffic/config", {
    limit_mb: Number(document.getElementById("inTrafficLimit").value || 0),
    auto_cut: document.getElementById("chkTrafficCut").checked,
  });
}

// 3. SMS
function updateSmsCounter() {
  const txt = document.getElementById("smsBody")?.value || "";
  const hasUnicode = /[^\x00-\x7F]/.test(txt);
  const single = hasUnicode ? 70 : 160;
  const multi = hasUnicode ? 67 : 153;
  const segs = txt.length <= single ? 1 : Math.ceil(txt.length / multi);
  const badge = document.getElementById("smsCharStat");
  if (badge) badge.textContent = `${txt.length} 字 · ${segs} 条`;
}

function extractOtp(text) {
  const m = String(text || "").match(/(?:验证码|code|OTP|PIN|校验码)[^\d]{0,12}(\d{4,8})/i) || String(text || "").match(/\b(\d{6})\b/);
  return m ? m[1] : null;
}

async function loadSms() {
  try {
    const dir = document.getElementById("smsDirFilter").value;
    const q = encodeURIComponent(document.getElementById("smsSearch").value.trim());
    const { data } = await api(`/api/sms?direction=${dir}&q=${q}`);
    const box = document.getElementById("smsList");
    if (!data.length) { box.innerHTML = `<div class="stat-sub" style="padding:14px 0">暂无短信记录</div>`; return; }
    box.innerHTML = data.map(s => {
      const otp = s.direction === "in" ? extractOtp(s.body) : null;
      return `
        <div class="list-item">
          <div class="sms-meta">
            <div class="row" style="gap:7px">
              <span class="pill ${s.direction === "in" ? "ok" : ""}">${s.direction === "in" ? "收到" : "发出"}</span>
              <span class="sms-peer">${esc(s.peer)}</span>
              <span>${esc(s.operator || "")}</span>
            </div>
            <div class="row" style="gap:6px">
              ${s.forwarded ? '<span class="pill ok">已转发</span>' : ""}
              <span class="mono">${fmtTime(s.created_at)}</span>
            </div>
          </div>
          <div class="sms-body">${esc(s.body)}</div>
          <div class="row">
            ${otp ? `<button class="btn btn-sm btn-primary" onclick="copyText('${otp}')">复制验证码 ${otp}</button>` : ""}
            <button class="btn btn-sm" onclick="document.getElementById('smsTo').value='${esc(s.peer)}';window.scrollTo(0,0);document.getElementById('smsBody').focus()">回复</button>
            <button class="btn btn-sm btn-danger" onclick="delItem('/api/sms/${s.id}', loadSms)">删除</button>
          </div>
        </div>
      `;
    }).join("");
  } catch (e) {
    toast(e.message, "err");
  }
}
async function sendSms() {
  const btn = document.getElementById("btnSendSms");
  const number = document.getElementById("smsTo").value.trim();
  const text = document.getElementById("smsBody").value;
  if (!number || !text) return toast("请输入号码和短信内容", "err");
  btn.disabled = true; btn.textContent = "发送中...";
  try {
    const res = await api("/api/sms/send", { method: "POST", body: { number, text } });
    toast(res.message);
    document.getElementById("smsBody").value = "";
    updateSmsCounter();
    loadSms();
  } catch (e) {
    toast(e.message, "err");
  } finally {
    btn.disabled = false;
    btn.innerHTML = `<svg class="ico ico-sm"><use href="#i-send"/></svg>发送短信`;
  }
}
async function syncSmsNow() {
  await postAction("/api/sms/sync", {}, "正在同步基带短信...");
  loadSms();
}

// 4. Calls
async function loadCalls() {
  try {
    const { data } = await api("/api/calls");
    document.getElementById("chkCallAutoReject").checked = !!data.auto_reject;
    document.getElementById("inCallDelay").value = data.delay_ms ?? 500;
    document.getElementById("txtCallWhitelist").value = (data.whitelist || []).join("\n");
    document.getElementById("callTable").innerHTML = (data.logs || []).map(c => `
      <tr>
        <td class="mono">${fmtTime(c.created_at)}</td>
        <td class="mono"><b>${esc(c.caller)}</b></td>
        <td><span class="pill ${c.action === "rejected" ? "warn" : ""}">${esc(c.action)}</span></td>
        <td>${esc(c.operator || "-")}</td>
        <td>${c.forwarded ? '<span class="pill ok">已转发</span>' : "-"}</td>
        <td><button class="btn btn-sm btn-danger" onclick="delItem('/api/calls/${c.id}', loadCalls)">删除</button></td>
      </tr>
    `).join("") || `<tr><td colspan="6" class="stat-sub" style="text-align:center;padding:16px">暂无来电记录</td></tr>`;
  } catch {}
}
async function saveCallConfig() {
  await postAction("/api/calls/config", {
    auto_reject: document.getElementById("chkCallAutoReject").checked,
    delay_ms: Number(document.getElementById("inCallDelay").value || 500),
    whitelist: document.getElementById("txtCallWhitelist").value,
  });
}

// 5. Forwarding Engine
function switchFwdSub(name, btn) {
  ["channels", "rules", "queue"].forEach(k => {
    document.getElementById(`fwd-${k}`).style.display = k === name ? "block" : "none";
  });
  btn.parentElement.querySelectorAll("button").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  if (name === "queue") loadQueue();
}

function insertTplVar(token) {
  const ta = document.getElementById("rlBody");
  if (!ta) return;
  const start = ta.selectionStart ?? ta.value.length;
  const end = ta.selectionEnd ?? ta.value.length;
  ta.value = ta.value.slice(0, start) + token + ta.value.slice(end);
  ta.focus();
  ta.selectionStart = ta.selectionEnd = start + token.length;
}

function renderChannelFields(cfg = {}) {
  const t = document.getElementById("chType").value;
  const box = document.getElementById("chDynamicFields");
  if (t === "smtp") {
    box.innerHTML = `
      <label class="field">SMTP 服务器<input type="text" id="cf_host" class="mono" value="${esc(cfg.host || "smtp.qq.com")}" /></label>
      <label class="field">端口 (SSL:465 / TLS:587)<input type="number" id="cf_port" value="${esc(cfg.port || 465)}" /></label>
      <label class="field">发件人邮箱<input type="text" id="cf_username" class="mono" value="${esc(cfg.username || "")}" placeholder="user@qq.com" /></label>
      <label class="field">SMTP 授权码 / 密码<input type="password" id="cf_password" value="${esc(cfg.password || "")}" /></label>
      <label class="field">收件人邮箱（逗号分隔，留空发给自己）<input type="text" id="cf_to" class="mono" value="${esc(cfg.to || "")}" /></label>
      <label class="field">发件显示名<input type="text" id="cf_from_name" value="${esc(cfg.from_name || "UFI-410 短信转发")}" /></label>
      <label class="row" style="margin-top:16px;font-size:13px"><input type="checkbox" id="cf_use_ssl" ${cfg.use_ssl !== false ? "checked" : ""} /> 启用 SSL (465)</label>
      <label class="row" style="margin-top:16px;font-size:13px"><input type="checkbox" id="cf_use_starttls" ${cfg.use_starttls ? "checked" : ""} /> 启用 STARTTLS (587)</label>
    `;
  } else if (t === "webhook") {
    box.innerHTML = `
      <label class="field" style="grid-column:1/-1">Webhook URL（支持 {{title}} {{body}} {{sender}} {{content}}）
        <input type="text" id="cf_url" class="mono" value="${esc(cfg.url || "")}" placeholder="https://example.com/hook" />
      </label>
      <label class="field">请求方式<select id="cf_method">
        <option value="POST" ${cfg.method === "POST" ? "selected" : ""}>POST</option>
        <option value="GET" ${cfg.method === "GET" ? "selected" : ""}>GET</option>
        <option value="PUT" ${cfg.method === "PUT" ? "selected" : ""}>PUT</option>
      </select></label>
      <label class="field">Content-Type<input type="text" id="cf_content_type" class="mono" value="${esc(cfg.content_type || "application/json")}" /></label>
      <label class="field" style="grid-column:1/-1">自定义 Headers (JSON，可选)
        <input type="text" id="cf_headers" class="mono" value="${esc(typeof cfg.headers === "object" ? JSON.stringify(cfg.headers) : (cfg.headers || ""))}" placeholder='{"Authorization":"Bearer xxx"}' />
      </label>
      <label class="field" style="grid-column:1/-1">Body 模板（留空发送标准 JSON）
        <textarea id="cf_body_template" class="mono" rows="3" placeholder='{"title":"{{title}}","content":"{{body}}"}'>${esc(cfg.body_template || "")}</textarea>
      </label>
    `;
  } else if (t === "pushplus") {
    box.innerHTML = `
      <label class="field">PushPlus Token<input type="text" id="cf_token" class="mono" value="${esc(cfg.token || "")}" /></label>
      <label class="field">群组编码 Topic（可选）<input type="text" id="cf_topic" value="${esc(cfg.topic || "")}" /></label>
      <label class="field">模板<select id="cf_template">
        <option value="txt" ${cfg.template === "txt" ? "selected" : ""}>txt</option>
        <option value="markdown" ${cfg.template === "markdown" ? "selected" : ""}>markdown</option>
        <option value="html" ${cfg.template === "html" ? "selected" : ""}>html</option>
      </select></label>
    `;
  } else if (t === "bark") {
    box.innerHTML = `
      <label class="field">Bark 服务器<input type="text" id="cf_server" class="mono" value="${esc(cfg.server || "https://api.day.app")}" /></label>
      <label class="field">Device Key<input type="text" id="cf_device_key" class="mono" value="${esc(cfg.device_key || "")}" /></label>
      <label class="field">分组<input type="text" id="cf_group" value="${esc(cfg.group || "UFI-410")}" /></label>
    `;
  } else if (t === "telegram") {
    box.innerHTML = `
      <label class="field">Bot Token<input type="text" id="cf_bot_token" class="mono" value="${esc(cfg.bot_token || "")}" /></label>
      <label class="field">Chat ID<input type="text" id="cf_chat_id" class="mono" value="${esc(cfg.chat_id || "")}" /></label>
      <label class="field">API 反代地址（可选）<input type="text" id="cf_api_base" class="mono" value="${esc(cfg.api_base || "https://api.telegram.org")}" /></label>
    `;
  } else if (t === "feishu" || t === "dingtalk") {
    box.innerHTML = `<label class="field" style="grid-column:1/-1">机器人 Webhook URL<input type="text" id="cf_webhook_url" class="mono" value="${esc(cfg.webhook_url || "")}" /></label>`;
  } else if (t === "serverchan") {
    box.innerHTML = `<label class="field">SendKey<input type="text" id="cf_sendkey" class="mono" value="${esc(cfg.sendkey || "")}" /></label>`;
  }
}

function presetSmtp(kind) {
  document.getElementById("chType").value = "smtp";
  const map = {
    qq: { host: "smtp.qq.com", port: 465, use_ssl: true, use_starttls: false },
    "163": { host: "smtp.163.com", port: 465, use_ssl: true, use_starttls: false },
    gmail: { host: "smtp.gmail.com", port: 587, use_ssl: false, use_starttls: true },
  };
  renderChannelFields(map[kind]);
  if (!document.getElementById("chName").value) document.getElementById("chName").value = `${kind.toUpperCase()} 邮箱转发`;
}

function collectChannelConfig() {
  const cfg = {};
  document.querySelectorAll("#chDynamicFields [id^='cf_']").forEach(el => {
    const k = el.id.slice(3);
    cfg[k] = el.type === "checkbox" ? el.checked : el.value;
  });
  return cfg;
}

async function saveChannel() {
  const idVal = document.getElementById("chId").value;
  const payload = {
    id: idVal ? Number(idVal) : null,
    name: document.getElementById("chName").value.trim(),
    channel_type: document.getElementById("chType").value,
    enabled: document.getElementById("chEnabled").checked,
    config: collectChannelConfig(),
  };
  if (!payload.name) return toast("请输入通道名称", "err");
  await postAction("/api/forward/channels", payload);
  resetChannelForm();
  loadChannels();
}
function resetChannelForm() {
  document.getElementById("chId").value = "";
  document.getElementById("chName").value = "";
  document.getElementById("chEnabled").checked = true;
  renderChannelFields({});
}
function editChannel(id) {
  const c = cachedChannels.find(x => x.id === id);
  if (!c) return;
  document.getElementById("chId").value = c.id;
  document.getElementById("chName").value = c.name;
  document.getElementById("chType").value = c.channel_type;
  document.getElementById("chEnabled").checked = !!c.enabled;
  renderChannelFields(c.config || {});
  window.scrollTo(0, 0);
}
async function loadChannels() {
  try {
    const { data } = await api("/api/forward/channels");
    cachedChannels = data;
    document.getElementById("channelList").innerHTML = data.map(c => `
      <div class="list-item ${c.enabled ? "active-card" : ""} row-between">
        <div class="row" style="gap:8px">
          <b>${esc(c.name)}</b>
          <span class="pill pill-sq">${esc(c.channel_type)}</span>
          <span class="pill ${c.enabled ? "ok" : ""}">${c.enabled ? "已启用" : "已停用"}</span>
        </div>
        <div class="row">
          <button class="btn btn-sm btn-ok" onclick="postAction('/api/forward/channels/${c.id}/test', {}, '正在发送测试通知...')">测试发送</button>
          <button class="btn btn-sm" onclick="editChannel(${c.id})">编辑</button>
          <button class="btn btn-sm btn-danger" onclick="delItem('/api/forward/channels/${c.id}', loadChannels)">删除</button>
        </div>
      </div>
    `).join("") || `<div class="stat-sub">尚未添加转发通道，请在上方配置邮箱 / Webhook / PushPlus 等通道。</div>`;
  } catch {}
}

async function loadRules() {
  try {
    const { data } = await api("/api/forward/rules");
    cachedRules = data;
    document.getElementById("ruleList").innerHTML = data.map(r => `
      <div class="list-item row-between">
        <div>
          <div class="row" style="gap:8px">
            <b>${esc(r.name)}</b>
            <span class="pill pill-sq ok">${(r.event_types || []).join(", ")}</span>
          </div>
          <div class="stat-sub mono" style="margin-top:4px">标题: ${esc(r.title_template)}</div>
        </div>
        <div class="row">
          <button class="btn btn-sm" onclick="editRule(${r.id})">编辑</button>
          <button class="btn btn-sm btn-danger" onclick="delItem('/api/forward/rules/${r.id}', loadRules)">删除</button>
        </div>
      </div>
    `).join("");
  } catch {}
}
function editRule(id) {
  const r = cachedRules.find(x => x.id === id);
  if (!r) return;
  document.getElementById("rlId").value = r.id;
  document.getElementById("rlName").value = r.name;
  document.getElementById("rlSender").value = r.sender_filter || "";
  document.getElementById("rlInc").value = r.include_keywords || "";
  document.getElementById("rlExc").value = r.exclude_keywords || "";
  document.getElementById("rlTitle").value = r.title_template || "";
  document.getElementById("rlBody").value = r.body_template || "";
  document.querySelectorAll(".rl-ev").forEach(cb => { cb.checked = (r.event_types || []).includes(cb.value); });
  window.scrollTo(0, 0);
}
function resetRuleForm() {
  document.getElementById("rlId").value = "";
  document.getElementById("rlName").value = "";
  document.getElementById("rlSender").value = "";
  document.getElementById("rlInc").value = "";
  document.getElementById("rlExc").value = "";
}
async function saveRule() {
  const evs = [...document.querySelectorAll(".rl-ev:checked")].map(x => x.value);
  await postAction("/api/forward/rules", {
    id: document.getElementById("rlId").value ? Number(document.getElementById("rlId").value) : null,
    name: document.getElementById("rlName").value.trim() || "自定义规则",
    enabled: true,
    event_types: evs,
    channel_ids: [],
    sender_filter: document.getElementById("rlSender").value.trim(),
    include_keywords: document.getElementById("rlInc").value.trim(),
    exclude_keywords: document.getElementById("rlExc").value.trim(),
    title_template: document.getElementById("rlTitle").value,
    body_template: document.getElementById("rlBody").value,
  });
  resetRuleForm();
  loadRules();
}
async function loadQueue() {
  try {
    const { data } = await api("/api/forward/queue");
    document.getElementById("queueTable").innerHTML = data.map(q => `
      <tr>
        <td class="mono">${fmtTime(q.created_at)}</td>
        <td><span class="pill pill-sq">${esc(q.event_type)}</span></td>
        <td>${esc(q.channel_name || q.channel_id)}</td>
        <td>${esc(q.title)}</td>
        <td><span class="pill ${q.status === "sent" ? "ok" : (q.status === "failed" ? "danger" : "warn")}">${esc(q.status)}</span></td>
        <td class="mono">${q.attempts}/${q.max_attempts}</td>
        <td style="max-width:220px;word-break:break-all;font-size:11.5px;color:var(--muted)">${esc(q.last_error || "-")}</td>
        <td>${q.status !== "sent" ? `<button class="btn btn-sm" onclick="postAction('/api/forward/queue/${q.id}/retry', {})">重发</button>` : "-"}</td>
      </tr>
    `).join("") || `<tr><td colspan="8" class="stat-sub" style="text-align:center;padding:16px">暂无队列记录</td></tr>`;
  } catch {}
}

// 6. eUICC
async function loadEuicc() {
  const chipBox = document.getElementById("euiccChipInfo");
  const profBox = document.getElementById("euiccProfiles");
  chipBox.textContent = "正在通过 QMI APDU 通道读取白卡 eUICC 信息...";
  try {
    const { data } = await api("/api/euicc");
    if (!data.available) {
      chipBox.innerHTML = `<span class="pill danger">lpac 未安装</span> ${esc(data.error)}`;
      profBox.innerHTML = "";
      return;
    }
    if (!data.card_detected) {
      chipBox.innerHTML = `<span class="pill warn">未检测到 eUICC 白卡或当前卡为普通 SIM</span><div class="stat-sub mono" style="margin-top:8px">${esc(data.error)}</div>`;
      profBox.innerHTML = "";
      return;
    }
    const c = data.chip || {};
    const info2 = c.EUICCInfo2 || {};
    chipBox.innerHTML = `
      <div class="kv"><span>EID</span><span class="kv-val">${esc(c.eidValue || "-")}</span></div>
      <div class="kv"><span>SGP.22 版本</span><span class="kv-val">${esc(info2.profileVersion || info2.svn || "-")}</span></div>
      <div class="kv"><span>可用 NVRAM</span><span class="kv-val">${info2.extCardResource?.freeNonVolatileMemory ? fmtBytes(info2.extCardResource.freeNonVolatileMemory) : "-"}</span></div>
    `;
    const list = data.profiles || [];
    profBox.innerHTML = list.map(p => {
      const en = p.profileState === "enabled";
      return `
        <div class="list-item ${en ? "active-card" : ""} row-between">
          <div>
            <div class="row" style="gap:8px">
              <b>${esc(p.profileNickname || p.profileName || p.serviceProviderName || "未命名配置")}</b>
              <span class="pill ${en ? "ok" : ""}">${en ? "已启用" : "已停用"}</span>
            </div>
            <div class="stat-sub mono" style="margin-top:4px">运营商: ${esc(p.serviceProviderName || "-")} · ICCID: <code>${esc(p.iccid)}</code></div>
          </div>
          <div class="row">
            ${en
              ? `<button class="btn btn-sm btn-warn" onclick="euiccToggle('${esc(p.iccid)}', false)">停用</button>`
              : `<button class="btn btn-sm btn-primary" onclick="euiccToggle('${esc(p.iccid)}', true)">切换启用</button>`
            }
            <button class="btn btn-sm" onclick="euiccRename('${esc(p.iccid)}', '${esc(p.profileNickname || "")}')">改备注</button>
          </div>
        </div>
      `;
    }).join("") || `<div class="stat-sub">白卡内暂无 eSIM Profile</div>`;
  } catch (e) {
    chipBox.textContent = e.message;
  }
}
async function euiccToggle(iccid, enable) {
  if (enable && !confirm(`确定切换到 eSIM (${iccid}) 吗？切换后基带将自动刷新注册（约 12 秒）。`)) return;
  await postAction(enable ? "/api/euicc/enable" : "/api/euicc/disable", { iccid }, "正在操作 eUICC 白卡...");
  setTimeout(loadEuicc, 6500);
  setTimeout(loadDashboard, 13000);
}
async function euiccRename(iccid, oldName) {
  const nickname = prompt("输入新备注名称：", oldName);
  if (nickname === null) return;
  await postAction("/api/euicc/nickname", { iccid, nickname });
  loadEuicc();
}

// 7. WiFi
async function loadWifi() {
  try {
    const { data } = await api("/api/wifi");
    document.getElementById("selNetMode").value = data.network_mode || "ap_sta";
    document.getElementById("inApSsid").value = data.ap_ssid || "";
    document.getElementById("selApChan").value = String(data.ap_channel || 11);
    document.getElementById("chkApHidden").checked = !!data.ap_hidden;
    if (lastDash?.settings?.ap_password !== undefined) {
      document.getElementById("inApPass").value = lastDash.settings.ap_password;
    }
    document.getElementById("savedWifiList").innerHTML = (data.saved_wifi || []).map(w => `
      <div class="list-item row-between" style="padding:9px 12px">
        <span class="row" style="gap:8px"><b>${esc(w.name)}</b> ${w.autoconnect ? '<span class="pill ok">自动连接</span>' : ""}</span>
        <button class="btn btn-sm btn-danger" onclick="postAction('/api/wifi/forget', {name:'${esc(w.name)}'})">忘记</button>
      </div>
    `).join("") || `<div class="stat-sub">暂未保存上级 WiFi</div>`;

    document.getElementById("clientTable").innerHTML = (data.clients || []).map(c => `
      <tr><td>${esc(c.hostname)}</td><td><code>${esc(c.ip)}</code></td><td><code>${esc(c.mac)}</code></td></tr>
    `).join("") || `<tr><td colspan="3" class="stat-sub" style="text-align:center;padding:16px">暂无无线客户端</td></tr>`;
  } catch {}
}
async function scanWifi() {
  const btn = document.getElementById("btnScanWifi");
  btn.disabled = true; btn.textContent = "扫描中...";
  try {
    const { data } = await api("/api/wifi/scan", { method: "POST" });
    document.getElementById("wifiScanList").innerHTML = (data || []).map(w => `
      <div class="list-item row-between" style="padding:9px 12px">
        <div>
          <div class="row" style="gap:8px"><b>${esc(w.ssid)}</b> ${w.in_use ? '<span class="pill ok">已连接</span>' : ""}</div>
          <div class="stat-sub mono">信号 ${w.signal}% · 信道 ${w.channel} · ${esc(w.security)}</div>
        </div>
        <button class="btn btn-sm btn-primary" onclick="document.getElementById('inStaSsid').value='${esc(w.ssid)}';document.getElementById('inStaPass').focus()">选择</button>
      </div>
    `).join("");
  } catch (e) {
    toast(e.message, "err");
  } finally {
    btn.disabled = false; btn.textContent = "扫描附近 WiFi";
  }
}
async function connectWifi() {
  const ssid = document.getElementById("inStaSsid").value.trim();
  const password = document.getElementById("inStaPass").value;
  await postAction("/api/wifi/connect", { ssid, password }, `正在连接上级 WiFi [${ssid}]...`);
  loadWifi();
}
async function saveApSettings() {
  if (!confirm("修改热点或网络模式可能导致当前无线连接短暂断开，确认应用？")) return;
  await postAction("/api/wifi/ap", {
    network_mode: document.getElementById("selNetMode").value,
    ap_ssid: document.getElementById("inApSsid").value.trim(),
    ap_password: document.getElementById("inApPass").value,
    ap_channel: Number(document.getElementById("selApChan").value || 11),
    ap_hidden: document.getElementById("chkApHidden").checked,
  }, "正在应用新热点拓扑...");
}

// 8. Web Command-Line Terminal
function appendTerm(text) {
  const scr = document.getElementById("termScreen");
  scr.textContent += text;
  if (scr.textContent.length > 120000) {
    scr.textContent = "... [早期输出已截断]\n" + scr.textContent.slice(-90000);
  }
  scr.scrollTop = scr.scrollHeight;
}
function clearTermOut() {
  document.getElementById("termScreen").textContent = "";
}
function copyTermOut() {
  copyText(document.getElementById("termScreen").textContent);
}
function toggleMultiLineTerm() {
  const box = document.getElementById("termMultiBox");
  const show = box.style.display === "none";
  box.style.display = show ? "block" : "none";
}
function onTermKey(ev) {
  if (ev.key === "Enter") {
    ev.preventDefault();
    execTermCmd(false);
  } else if (ev.key === "ArrowUp") {
    if (!termHistory.length) return;
    ev.preventDefault();
    termHistIdx = Math.max(0, termHistIdx - 1);
    ev.target.value = termHistory[termHistIdx] || "";
  } else if (ev.key === "ArrowDown") {
    if (!termHistory.length) return;
    ev.preventDefault();
    termHistIdx = Math.min(termHistory.length, termHistIdx + 1);
    ev.target.value = termHistory[termHistIdx] || "";
  }
}
function runQuickTerm(cmd) {
  document.getElementById("inTermCmd").value = cmd;
  execTermCmd(false);
}
async function execTermCmd(isMulti = false) {
  const inputEl = isMulti ? document.getElementById("txtTermScript") : document.getElementById("inTermCmd");
  const cmd = inputEl.value.trim();
  if (!cmd) return;
  if (!isMulti) {
    termHistory.push(cmd);
    termHistIdx = termHistory.length;
    inputEl.value = "";
  }
  const btn = document.getElementById("btnTermRun");
  btn.disabled = true;
  const timeout = Number(document.getElementById("selTermTimeout").value || 30);
  appendTerm(`\nroot@ufi:${termCwd}# ${cmd}\n`);
  try {
    const { data } = await api("/api/system/exec", {
      method: "POST",
      body: { cmd, cwd: termCwd, timeout },
    });
    if (data.cwd) {
      termCwd = data.cwd;
      document.getElementById("termCwdBadge").textContent = `root@ufi:${termCwd}#`;
    }
    if (data.stdout) appendTerm(data.stdout + "\n");
    if (data.stderr) appendTerm(`[stderr] ${data.stderr}\n`);
    if (data.exit_code !== 0) appendTerm(`[exit ${data.exit_code} · ${data.duration_ms}ms]\n`);
  } catch (e) {
    appendTerm(`[error] ${e.message}\n`);
  } finally {
    btn.disabled = false;
    if (!isMulti) document.getElementById("inTermCmd").focus();
  }
}

// 9. System & Geek
function quickAt(cmd) {
  document.getElementById("inAtCmd").value = cmd;
  runAtCmd();
}
async function saveSysSettings() {
  await postAction("/api/system/settings", {
    device_name: document.getElementById("inDevName").value.trim(),
    cpu_governor: document.getElementById("selCpuGov").value,
    cpu_max_freq_khz: Number(document.getElementById("selCpuFreq").value),
    led_mode: document.getElementById("selLedMode").value,
    led_night_off_enabled: !!document.getElementById("chkLedNightOff")?.checked,
    led_night_start: document.getElementById("inLedNightStart")?.value.trim() || "23:30",
    led_night_end: document.getElementById("inLedNightEnd")?.value.trim() || "07:00",
    auto_reboot_cron: document.getElementById("inCronReboot").value.trim(),
    heartbeat_interval_hours: Number(document.getElementById("inHbHours").value || 24),
    smart_thermal_enabled: document.getElementById("chkSmartThermal").checked,
    watchdog_enabled: document.getElementById("chkWatchdog").checked,
    boot_notify_enabled: document.getElementById("chkBootNotify").checked,
    heartbeat_enabled: document.getElementById("chkHbEnabled").checked,
    sms_auto_delete_modem: document.getElementById("chkAutoDelSms").checked,
    sms_max_keep: Number(document.getElementById("inSmsKeep").value || 500),
    call_max_keep: Number(document.getElementById("inCallKeep").value || 300),
    queue_max_keep: Number(document.getElementById("inQueueKeep").value || 300),
    traffic_keep_days: Number(document.getElementById("inTrafDays").value || 90),
  });
}
async function testLed(color, pattern) {
  await postAction("/api/system/led/test", { color, pattern, seconds: 8 });
}
async function changePwd() {
  await postAction("/api/auth/password", {
    old_password: document.getElementById("inOldPwd").value,
    new_password: document.getElementById("inNewPwd").value,
  });
  document.getElementById("inOldPwd").value = "";
  document.getElementById("inNewPwd").value = "";
}
async function runDiag(action) {
  const out = document.getElementById("diagOut");
  out.textContent = "执行中...";
  try {
    const target = document.getElementById("inPingHost").value.trim();
    const { data } = await api("/api/system/diag", { method: "POST", body: { action, target } });
    out.textContent = data.output || "(无输出)";
  } catch (e) {
    out.textContent = `错误: ${e.message}`;
  }
}
async function runAtCmd() {
  const out = document.getElementById("diagOut");
  const target = document.getElementById("inAtCmd").value.trim();
  if (!target) return;
  out.textContent = `发送 ${target} ...`;
  try {
    const { data } = await api("/api/system/diag", { method: "POST", body: { action: "at_cmd", target } });
    out.textContent = data.output || "(无输出)";
  } catch (e) {
    out.textContent = `错误: ${e.message}`;
  }
}
async function rebootDevice(mode) {
  const msg = mode === "bootloader"
    ? "确定重启进入 lk2nd Fastboot 救砖模式吗？（进入后需连电脑执行 fastboot 或断电重插退出）"
    : "确定要重启棒子吗？";
  if (!confirm(msg)) return;
  await postAction("/api/system/reboot", { mode });
}
async function delItem(url, cb) {
  if (!confirm("确定删除此项？")) return;
  try {
    await api(url, { method: "DELETE" });
    toast("已删除");
    if (cb) cb();
  } catch (e) {
    toast(e.message, "err");
  }
}

// ---------------- 10. AdGuard Home DNS Center ----------------
let _dnsCache = null;

async function loadDns() {
  try {
    const { data: d } = await api("/api/dns/status");
    _dnsCache = d;
    document.getElementById("dnsState").textContent = d.running ? "运行中" : (d.installed ? "已停用" : "未安装");
    document.getElementById("dnsMeta").textContent = d.running
      ? `${d.version || "AdGuard"} · 内存 ${d.rss_mb} MB · Port 53`
      : "Port 53 当前由 dnsmasq 托管";
    document.getElementById("dnsBlocked").textContent = d.running
      ? `${d.stats.blocked.toLocaleString()} (${d.stats.blocked_pct}%)`
      : "--";
    document.getElementById("dnsQStat").textContent = d.running
      ? `总查询 ${d.stats.queries.toLocaleString()} · 平均 ${d.stats.avg_ms} ms`
      : "启用后自动统计";
    document.getElementById("dnsRulesCnt").textContent = d.running ? d.total_rules.toLocaleString() : "--";
    document.getElementById("dnsLanIp").textContent = d.lan_ip || "192.168.68.1";

    const banner = document.getElementById("dnsClientBanner");
    if (banner) {
      if (!d.running) {
        banner.style.display = "none";
      } else {
        banner.style.display = "block";
        const clients = Array.isArray(d.lan_clients) ? d.lan_clients : [];
        const lanCnt = Number(d.lan_clients_count ?? clients.length);
        const lanIp = esc(d.lan_ip || "192.168.68.1");
        const hostOk = d.host_dns_self ? `<span class="pill ok">本机已接管</span>` : `<span class="pill warn">本机未走本地 DNS</span>`;
        if (lanCnt > 0) {
          const preview = clients.slice(0, 8).map(ip => `<span class="pill pill-sq mono">${esc(ip)}</span>`).join(" ");
          banner.style.borderColor = "var(--ok, #16a34a)";
          banner.innerHTML = `
            <div class="row-between" style="flex-wrap:wrap;gap:8px">
              <div class="row" style="gap:8px;flex-wrap:wrap">
                <span class="pill ok">已接管 ${lanCnt} 台局域网设备</span>
                ${hostOk}
                <span class="stat-sub" style="margin:0">AdGuard Home 正在为以下客户端提供过滤与防污染解析：</span>
              </div>
              <div class="row" style="gap:6px;flex-wrap:wrap">${preview}</div>
            </div>`;
        } else {
          banner.style.borderColor = "#d97706";
          banner.innerHTML = `
            <div class="row" style="gap:8px;flex-wrap:wrap;margin-bottom:6px">
              <span class="pill warn">暂无局域网设备接入 DNS</span>
              ${hostOk}
              <b style="font-size:13px">AdGuard Home 服务与 ${Number(d.total_rules || 0).toLocaleString()} 条规则均正常，但手机/电脑尚未把 DNS 指向 ${lanIp}</b>
            </div>
            <div class="stat-sub" style="line-height:1.7">
              1. <b>路由器全局生效（推荐）</b>：登录路由器后台 → LAN/DHCP 设置，将主 DNS 设为 <code class="mono">${lanIp}</code>（备用 DNS 留空或填 <code class="mono">223.5.5.5</code>）；<b>若路由器下发了 IPv6 DNS (RDNSS)，请同时关闭或改指向本机</b>，否则手机/Win11 会优先走 IPv6 绕过去广告。<br/>
              2. <b>单台设备快速测试</b>：在手机/电脑 WiFi 设置中将 DNS 改为手动 <code class="mono">${lanIp}</code>，然后刷新本页即可看到拦截计数与来源 IP。<br/>
              3. <b>代理客户端提示</b>：开启 FlClash/Clash 时，客户端自带 DNS 会接管域名解析，不会默认经过本机；如需同时生效，请将客户端上游 DNS/直连 DNS 设为 <code class="mono">${lanIp}</code>。
            </div>`;
        }
      }
    }

    const link = document.getElementById("dnsNativeLink");
    if (link) link.href = `http://${location.hostname}:3000`;

    document.getElementById("swDnsService").checked = !!d.running;
    document.getElementById("swDnsProtect").checked = !!d.protection_enabled;
    document.getElementById("swDnsProtect").disabled = !d.running;

    const cfg = d.dns_config || {};
    document.getElementById("inDnsUpstreams").value = (cfg.upstream_dns || []).join("\n");
    document.getElementById("inDnsBootstrap").value = (cfg.bootstrap_dns || []).join("\n");
    document.getElementById("inDnsMode").value = cfg.upstream_mode || "parallel";
    document.getElementById("chkDnssec").checked = !!cfg.dnssec_enabled;
    document.getElementById("inDnsUserRules").value = (d.user_rules || []).join("\n");

    // Filters table
    const ft = document.getElementById("dnsFilterTable");
    const flts = d.filters || [];
    if (!flts.length) {
      ft.innerHTML = `<tr><td colspan="4" class="stat-sub">${d.running ? "暂无规则订阅" : "开启服务后查看"}</td></tr>`;
    } else {
      ft.innerHTML = flts.map((f, idx) => `
        <tr>
          <td><div style="font-weight:500">${esc(f.name)}</div><div class="stat-sub mono" style="font-size:11px;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(f.url)}">${esc(f.url)}</div></td>
          <td class="mono tnum">${Number(f.rules_count || 0).toLocaleString()}</td>
          <td><label class="toggle"><input type="checkbox" ${f.enabled ? "checked" : ""} onchange="toggleDnsFilter(${idx}, this.checked)" /><span class="slider"></span></label></td>
          <td><button class="btn btn-sm btn-danger" onclick="delDnsFilter(${idx})"><svg class="ico ico-sm"><use href="#i-trash"/></svg></button></td>
        </tr>`).join("");
    }

    // Rewrites table
    const rt = document.getElementById("dnsRewriteTable");
    const rws = d.rewrites || [];
    if (!rws.length) {
      rt.innerHTML = `<tr><td colspan="3" class="stat-sub">暂无本地域名解析</td></tr>`;
    } else {
      rt.innerHTML = rws.map((r, idx) => `
        <tr>
          <td class="mono">${esc(r.domain)}</td>
          <td class="mono">${esc(r.answer)}</td>
          <td><button class="btn btn-sm btn-danger" onclick="delDnsRewrite(${idx})"><svg class="ico ico-sm"><use href="#i-trash"/></svg></button></td>
        </tr>`).join("");
    }

    // Query log table
    const lt = document.getElementById("dnsLogTable");
    const logs = d.recent_logs || [];
    if (!logs.length) {
      lt.innerHTML = `<tr><td colspan="5" class="stat-sub">暂无最近查询记录</td></tr>`;
    } else {
      lt.innerHTML = logs.map(l => `
        <tr>
          <td class="mono" style="word-break:break-all">${esc(l.domain)}</td>
          <td class="mono">${esc(l.qtype)}</td>
          <td class="mono">${esc(l.client)}</td>
          <td><span class="pill ${l.blocked ? "err" : "ok"}">${l.blocked ? "已拦截" : "放行"}</span></td>
          <td class="mono tnum">${l.elapsed_ms} ms</td>
        </tr>`).join("");
    }
  } catch (e) {
    toast(e.message, "err");
  }
}

async function toggleDnsService(en) {
  await postAction("/api/dns/service", { enabled: en }, en ? "正在启动 AdGuard Home 并接管 53 端口..." : "正在停止 AdGuard Home 并恢复默认 DNS...");
  loadDns();
}
async function toggleDnsProtect(en) {
  await postAction("/api/dns/protection", { enabled: en });
}
async function saveDnsUpstream() {
  await postAction("/api/dns/upstream", {
    upstream_dns: document.getElementById("inDnsUpstreams").value,
    bootstrap_dns: document.getElementById("inDnsBootstrap").value,
    upstream_mode: document.getElementById("inDnsMode").value,
    dnssec_enabled: document.getElementById("chkDnssec").checked,
  }, "正在应用防污染加密上游...");
}
async function addDnsFilter() {
  const name = document.getElementById("inDnsFltName").value.trim();
  const url = document.getElementById("inDnsFltUrl").value.trim();
  if (!url) return toast("请输入规则 URL", "err");
  await postAction("/api/dns/filters", { action: "add", name: name || url, url, enabled: true }, "正在下载并加载规则...");
  document.getElementById("inDnsFltName").value = "";
  document.getElementById("inDnsFltUrl").value = "";
  loadDns();
}
async function toggleDnsFilter(idx, en) {
  const f = (_dnsCache?.filters || [])[idx];
  if (!f) return;
  await postAction("/api/dns/filters", { action: "toggle", name: f.name, url: f.url, enabled: en }, "正在更新规则状态...");
  loadDns();
}
async function delDnsFilter(idx) {
  const f = (_dnsCache?.filters || [])[idx];
  if (!f || !confirm(`确定删除规则「${f.name}」？`)) return;
  await postAction("/api/dns/filters", { action: "delete", name: f.name, url: f.url });
  loadDns();
}
async function refreshDnsFilters() {
  await postAction("/api/dns/filters/refresh", {}, "正在更新规则（遇墙自动启用清洗代理兜底）...");
  loadDns();
}
async function addDnsRewrite() {
  const domain = document.getElementById("inRwDom").value.trim();
  const answer = document.getElementById("inRwAns").value.trim();
  if (!domain || !answer) return toast("请填写本地域名与目标 IP", "err");
  await postAction("/api/dns/rewrites", { action: "add", domain, answer });
  document.getElementById("inRwDom").value = "";
  document.getElementById("inRwAns").value = "";
  loadDns();
}
async function delDnsRewrite(idx) {
  const r = (_dnsCache?.rewrites || [])[idx];
  if (!r || !confirm(`确定删除 ${r.domain} -> ${r.answer}？`)) return;
  await postAction("/api/dns/rewrites", { action: "delete", domain: r.domain, answer: r.answer });
  loadDns();
}
async function saveDnsUserRules() {
  await postAction("/api/dns/user-rules", { rules: document.getElementById("inDnsUserRules").value });
}
async function runDnsTest() {
  const dom = document.getElementById("inDnsTest").value.trim();
  const out = document.getElementById("dnsTestOut");
  if (!dom) return;
  out.textContent = `正在向 127.0.0.1:53 查询 ${dom} ...`;
  try {
    const { data } = await api("/api/dns/test", { method: "POST", body: { domain: dom } });
    const statusTxt = data.blocked ? "已拦截 (广告/黑名单)" : "已放行解析";
    out.textContent = `${data.domain} -> ${statusTxt} | IP: ${(data.ips || []).join(", ") || "无"} | 耗时 ${data.latency_ms} ms`;
  } catch (e) {
    out.textContent = `测试失败: ${e.message}`;
  }
}

// ---------------- 11. Proxy Subscription Cleaner ----------------
let _subCache = null;
let _subPollTimer = null;

async function loadSubclean() {
  try {
    const { data: d } = await api("/api/subclean/status");
    _subCache = d;
    const lr = d.last_result || {};
    const cfg = d.config || {};

    document.getElementById("subAlive").textContent = lr.alive_count !== undefined
      ? `${lr.alive_count} / ${lr.total_raw}`
      : "--";
    document.getElementById("subLastTime").textContent = lr.updated_str
      ? `${lr.updated_str}（耗时 ${lr.duration_sec}s）`
      : "尚未执行清洗";
    document.getElementById("subAiOk").textContent = lr.gemini_ok !== undefined ? `${lr.gemini_ok} 个 Gem` : "--";
    document.getElementById("subAiDetail").textContent = lr.gemini_ok !== undefined
      ? `Gemini ${lr.gemini_ok} · GPT ${lr.chatgpt_ok || 0} · Claude ${lr.claude_ok || 0}`
      : "Gemini -- · GPT -- · Claude --";
    document.getElementById("subResCnt").textContent = lr.residential_count !== undefined ? `${lr.residential_count} 个住宅` : "--";
    document.getElementById("subCacheCnt").textContent = `IP 纯净度缓存 ${d.ip_cache_count || 0} 条（${cfg.ip_cache_hours || 36}h）`;
    document.getElementById("subGistState").textContent = lr.gist_synced ? "已同步云端" : (cfg.gist_token_set ? "已配置待同步" : "未配置");
    document.getElementById("subMihomoState").textContent = d.running ? "Mihomo 探测运行中..." : "Mihomo 按需拉起 · 待机 0 MB";

    const cellWarn = document.getElementById("subCellWarn");
    if (cellWarn) cellWarn.style.display = d.on_cellular_or_hotspot ? "inline-flex" : "none";

    document.getElementById("subGistRawUrl").textContent = cfg.gist_raw_url || "未配置（请在下侧填写 Gist 信息）";
    const tokQ = cfg.local_token ? `?token=${encodeURIComponent(cfg.local_token)}` : "";
    document.getElementById("subLocalUrl").textContent = `${location.origin}/sub/clean.yaml${tokQ}`;

    // Config form
    document.getElementById("swSubEnabled").checked = !!cfg.enabled;
    document.getElementById("swSubSkipCell").checked = !!cfg.skip_on_cellular;
    document.getElementById("inSubHours").value = (cfg.schedule_hours || []).join(",");
    document.getElementById("inSubConc").value = cfg.concurrency || 6;
    document.getElementById("inSubCacheH").value = cfg.ip_cache_hours || 36;
    document.getElementById("inSubLocalTok").value = cfg.local_token || "";
    document.getElementById("inGistUser").value = cfg.gist_user || "";
    document.getElementById("inGistId").value = cfg.gist_id || "";
    document.getElementById("inGistFile").value = cfg.gist_filename || "clean.yaml";
    document.getElementById("inGistTok").placeholder = cfg.gist_token_set ? "已安全存储（留空则保持不变）" : "ghp_...";
    document.getElementById("inSubRules").value = cfg.custom_rules || "";

    // Subscriptions table
    const st = document.getElementById("subListTable");
    const subs = d.subs || [];
    if (!subs.length) {
      st.innerHTML = `<tr><td colspan="5" class="stat-sub">尚未添加机场订阅链接</td></tr>`;
    } else {
      st.innerHTML = subs.map(s => {
        const bCls = s.last_status === "ok" ? "ok" : (s.last_status === "error" ? "err" : "");
        const bTxt = s.last_status === "ok" ? "正常" : (s.last_status === "error" ? "失败" : "待拉取");
        return `
        <tr>
          <td><div style="font-weight:500">${esc(s.name)}</div><div class="stat-sub mono" style="font-size:11px">${esc(s.url_masked || "")}</div></td>
          <td class="mono tnum" style="font-size:12px">${esc(s.short_tag)}${s.total_gb > 0 ? `<div class="stat-sub">${s.used_gb}/${s.total_gb} GB</div>` : ""}</td>
          <td class="mono tnum">${s.last_node_count || 0}</td>
          <td><span class="pill ${bCls}" title="${esc(s.last_error || "")}">${bTxt}</span></td>
          <td><button class="btn btn-sm btn-danger" onclick="delProxySub(${s.id})"><svg class="ico ico-sm"><use href="#i-trash"/></svg></button></td>
        </tr>`;
      }).join("");
    }

    // Populate region filter dropdown
    const nodes = lr.nodes || [];
    const sel = document.getElementById("selSubRegion");
    const prevReg = sel.value || "ALL";
    const regCounts = {};
    nodes.forEach(n => { regCounts[n.region_cn] = (regCounts[n.region_cn] || 0) + 1; });
    sel.innerHTML = `<option value="ALL">全部地区 (${nodes.length})</option>` +
      Object.entries(regCounts).map(([k, v]) => `<option value="${esc(k)}">${esc(k)} (${v})</option>`).join("");
    if ([...sel.options].some(o => o.value === prevReg)) sel.value = prevReg;

    renderSubNodes();

    // Runs history table
    const rt = document.getElementById("subRunsTable");
    const runs = d.runs || [];
    if (!runs.length) {
      rt.innerHTML = `<tr><td colspan="5" class="stat-sub">暂无历史清洗记录</td></tr>`;
    } else {
      rt.innerHTML = runs.map(r => {
        const cls = r.status === "ok" ? "ok" : (r.status === "error" ? "err" : "warn");
        return `
        <tr style="cursor:pointer" onclick="viewRunLog(${r.id})" title="${esc(r.summary || "")}">
          <td class="mono tnum" style="font-size:11.5px">${fmtTime(r.created_at)}</td>
          <td><span class="pill ${cls}">${esc(r.trigger_type === "scheduled" ? "定时" : "手动")}·${esc(r.status)}</span></td>
          <td class="mono tnum">${r.alive_count}/${r.total_raw} · Gem ${r.gemini_ok}</td>
          <td><span class="pill ${r.gist_synced ? "ok" : ""}">${r.gist_synced ? "已推" : "-"}</span></td>
          <td class="mono tnum">${r.duration_sec}s</td>
        </tr>`;
      }).join("");
    }

    // Progress & live polling
    updateSubProgress(d.running, d.progress);
    if (d.running) {
      if (!_subPollTimer) _subPollTimer = setInterval(pollSubLog, 2500);
    } else if (_subPollTimer) {
      clearInterval(_subPollTimer);
      _subPollTimer = null;
    }
  } catch (e) {
    toast(e.message, "err");
  }
}

function updateSubProgress(running, prog) {
  const box = document.getElementById("subProgBox");
  const btn = document.getElementById("btnRunSubclean");
  if (btn) btn.disabled = !!running;
  if (!prog) return;
  if (running) {
    box.style.display = "block";
    const pct = prog.total > 0 ? Math.min(99, Math.round((prog.done * 100) / prog.total)) : 12;
    document.getElementById("subProgMsg").textContent = `[${prog.phase}] ${prog.message || "运行中..."}`;
    document.getElementById("subProgPct").textContent = `${pct}%`;
    document.getElementById("subProgBar").style.width = `${pct}%`;
  } else {
    box.style.display = "none";
  }
  if ((prog.logs || []).length) {
    document.getElementById("subLiveLog").textContent = prog.logs.join("\n");
  }
}

function _chkBadge(label, st) {
  if (st === "ok") return `<span class="pill ok" style="padding:1px 5px;font-size:11px">${label}</span>`;
  if (st === "orig") return `<span class="pill warn" style="padding:1px 5px;font-size:11px">${label}自</span>`;
  if (st === "region") return `<span class="pill warn" style="padding:1px 5px;font-size:11px">${label}区</span>`;
  return `<span class="pill" style="padding:1px 5px;font-size:11px;opacity:.45">${label}</span>`;
}

function renderSubNodes() {
  const nodes = (_subCache?.last_result?.nodes) || [];
  const reg = document.getElementById("selSubRegion")?.value || "ALL";
  const gemOnly = !!document.getElementById("chkSubGemOnly")?.checked;
  const filtered = nodes.filter(n => {
    if (reg !== "ALL" && n.region_cn !== reg) return false;
    if (gemOnly && (n.checks?.gemini !== "ok")) return false;
    return true;
  });
  const tb = document.getElementById("subNodesTable");
  if (!filtered.length) {
    tb.innerHTML = `<tr><td colspan="5" class="stat-sub">暂无匹配节点</td></tr>`;
    return;
  }
  tb.innerHTML = filtered.slice(0, 150).map(n => {
    const c = n.checks || {};
    const badges = [
      _chkBadge("Gem", c.gemini),
      _chkBadge("GPT", c.chatgpt),
      _chkBadge("Cla", c.claude),
      _chkBadge("NF", c.netflix),
      _chkBadge("Goo", c.google),
      _chkBadge("GH", c.github),
    ].join(" ");
    const purCls = (n.purity_tag || "").includes("优") ? "ok" : ((n.purity_tag || "").includes("差") ? "err" : "");
    return `
      <tr>
        <td><div style="font-weight:500">${esc(n.name)}</div><div class="stat-sub" style="font-size:11px">${esc(n.orig_name)}</div></td>
        <td class="mono tnum">${n.delay_ms} ms</td>
        <td><span class="pill ${purCls}">${esc(n.purity_tag || "--")}</span><div class="stat-sub mono" style="font-size:11px">${esc(n.exit_ip || "-")}${n.fraud_score >= 0 ? ` · 风险${n.fraud_score}` : ""}</div></td>
        <td><div class="row" style="gap:4px">${badges}</div></td>
        <td style="font-size:12px">${esc(n.sub)}</td>
      </tr>`;
  }).join("");
}

async function saveProxySub() {
  const name = document.getElementById("inSubName").value.trim();
  const url = document.getElementById("inSubUrl").value.trim();
  const billing_type = document.getElementById("inSubBill").value;
  if (!name || !url) return toast("请填写机场简称与订阅链接", "err");
  await postAction("/api/subclean/subs", { name, url, billing_type, enabled: true });
  document.getElementById("inSubName").value = "";
  document.getElementById("inSubUrl").value = "";
  loadSubclean();
}
async function delProxySub(id) {
  await delItem(`/api/subclean/subs/${id}`, loadSubclean);
}
async function saveSubcleanConfig() {
  const payload = {
    enabled: document.getElementById("swSubEnabled").checked,
    skip_on_cellular: document.getElementById("swSubSkipCell").checked,
    schedule_hours: document.getElementById("inSubHours").value,
    concurrency: Number(document.getElementById("inSubConc").value || 6),
    ip_cache_hours: Number(document.getElementById("inSubCacheH").value || 36),
    local_token: document.getElementById("inSubLocalTok").value.trim(),
    gist_user: document.getElementById("inGistUser").value.trim(),
    gist_id: document.getElementById("inGistId").value.trim(),
    gist_filename: document.getElementById("inGistFile").value.trim() || "clean.yaml",
    custom_rules: document.getElementById("inSubRules").value,
  };
  const tok = document.getElementById("inGistTok").value.trim();
  if (tok) payload.gist_token = tok;
  await postAction("/api/subclean/config", payload);
  document.getElementById("inGistTok").value = "";
  loadSubclean();
}
async function runSubclean(force = true) {
  try {
    const res = await api("/api/subclean/run", { method: "POST", body: { force } });
    toast(res.message || "清洗任务已启动");
    if (!_subPollTimer) _subPollTimer = setInterval(pollSubLog, 2500);
    pollSubLog();
  } catch (e) {
    toast(e.message, "err");
  }
}
async function pollSubLog() {
  try {
    const { data } = await api("/api/subclean/log");
    updateSubProgress(data.running, data.progress);
    if (!data.running && _subPollTimer) {
      clearInterval(_subPollTimer);
      _subPollTimer = null;
      loadSubclean();
    }
  } catch {}
}
async function viewRunLog(runId) {
  try {
    const { data } = await api(`/api/subclean/log?run_id=${runId}`);
    if (data && data.log_text) {
      document.getElementById("subLiveLog").textContent = data.log_text;
      toast(`已加载第 #${runId} 次清洗日志`);
    }
  } catch (e) {
    toast(e.message, "err");
  }
}

// ---------------- 12. Daily Auto Check-in (Bilibili + Baidu Tieba) ----------------
let _ckPollTimer = null;

async function loadCheckin() {
  try {
    const { data: d } = await api("/api/checkin/status");
    const cfg = d.config || {};
    const lb = d.last_bili || {};
    const lt = d.last_tieba || {};

    const accts = lb.accounts || [];
    if (accts.length > 1) {
      const okN = accts.filter(a => a.ok).length;
      document.getElementById("ckBiliExp").textContent = `${okN}/${accts.length} 账号`;
      document.getElementById("ckBiliMeta").textContent = accts.map(a => a.ok ? `${a.username}(${a.today_exp}/65)` : `${a.label}:失败`).join(" · ");
    } else {
      document.getElementById("ckBiliExp").textContent = lb.today_exp !== undefined ? `${lb.today_exp} / 65` : "-- / 65";
      document.getElementById("ckBiliMeta").textContent = lb.username
        ? `${lb.username} (Lv.${lb.level}) · 余币 ${lb.money} · ${lb.updated_str}`
        : (cfg.bili_sessdata_set ? "凭据已配置 · 等待运行" : "尚未配置 B 站 Cookie");
    }
    const exList = cfg.bili_extra_accounts || [];
    const exCntEl = document.getElementById("ckBiliExtraCount");
    const exBox = document.getElementById("ckBiliExtraList");
    if (exCntEl) exCntEl.textContent = `${exList.length} 个副账号`;
    if (exBox) {
      exBox.innerHTML = exList.length ? exList.map(a => `
        <div class="row-between" style="padding:6px 8px;border:1px solid var(--border);border-radius:var(--radius-sm);margin-bottom:5px;font-size:12px">
          <div><b>${esc(a.username || a.label)}</b> <span class="stat-sub mono">${a.uid ? `UID ${esc(a.uid)}` : esc(a.label)}</span> · <span class="pill ${a.sessdata_set && a.jct_set ? "ok" : "warn"}">${a.sessdata_set && a.jct_set ? "凭据已存" : "缺失"}</span></div>
          <button class="btn btn-sm btn-danger" onclick="delBiliExtraAccount('${esc(a.id)}')">删</button>
        </div>`).join("") : `<div class="stat-sub">暂无额外副账号</div>`;
    }
    if (lb.tasks) {
      const t = lb.tasks;
      document.getElementById("ckBiliTasks").textContent =
        `登${t.login ? "✓" : "✗"} · 观${t.watch ? "✓" : "✗"} · 享${t.share ? "✓" : "✗"} · 币${t.coins || 0}/5`;
      document.getElementById("ckBiliExtra").textContent = `直播: ${t.live || "-"} · 漫画: ${t.manga || "-"}`;
    } else {
      document.getElementById("ckBiliTasks").textContent = "--";
      document.getElementById("ckBiliExtra").textContent = "直播 -- · 漫画 --";
    }

    document.getElementById("ckTiebaStat").textContent = lt.total_bars !== undefined
      ? `${lt.done_total} / ${lt.total_bars} 吧`
      : "--";
    document.getElementById("ckTiebaMeta").textContent = lt.total_bars !== undefined
      ? `一键签 ${lt.msign_count} · 逐吧 ${lt.single_count} · 失败 ${lt.failed_count} · +${lt.bonus_exp}经验`
      : (cfg.tieba_bduss_set ? "BDUSS 已配置 · 等待运行" : "尚未配置贴吧 BDUSS");

    document.getElementById("ckSchedVal").textContent = `${cfg.tieba_time || "07:30"} / ${cfg.bili_time || "07:35"}`;
    const cw = document.getElementById("ckCellWarn");
    if (cw) cw.style.display = d.on_cellular_or_hotspot ? "inline-flex" : "none";

    // Badges
    const bb = document.getElementById("ckBiliCredBadge");
    bb.className = `pill ${cfg.bili_sessdata_set && cfg.bili_jct_set ? "ok" : "warn"}`;
    bb.textContent = cfg.bili_sessdata_set && cfg.bili_jct_set ? "凭据已存" : "待填 Cookie";
    const tb = document.getElementById("ckTiebaCredBadge");
    tb.className = `pill ${cfg.tieba_bduss_set ? "ok" : "warn"}`;
    tb.textContent = cfg.tieba_bduss_set ? (cfg.tieba_stoken_set ? "BDUSS+STOKEN 已存" : "BDUSS 已存") : "待填 BDUSS";

    // Form fields
    document.getElementById("swCkSkipCell").checked = !!cfg.skip_on_cellular;
    document.getElementById("swCkPush").checked = !!cfg.push_report;
    document.getElementById("swBiliEn").checked = !!cfg.bili_enabled;
    document.getElementById("inBiliTime").value = cfg.bili_time || "07:35";
    document.getElementById("inBiliCoins").value = cfg.bili_coin_target ?? 5;
    document.getElementById("inBiliReserve").value = cfg.bili_coin_reserve ?? 5;
    document.getElementById("inBiliUid").value = cfg.bili_uid || "";
    document.getElementById("chkBiliLike").checked = !!cfg.bili_coin_like;
    document.getElementById("chkBiliLv6").checked = !!cfg.bili_stop_coin_lv6;
    document.getElementById("chkBiliLive").checked = !!cfg.bili_live_sign;
    document.getElementById("chkBiliManga").checked = !!cfg.bili_manga_sign;
    document.getElementById("swTiebaEn").checked = !!cfg.tieba_enabled;
    document.getElementById("swTiebaMsign").checked = !!cfg.tieba_use_msign;
    document.getElementById("inTiebaTime").value = cfg.tieba_time || "07:30";
    document.getElementById("inTiebaDelay").value = cfg.tieba_delay_sec ?? 2.0;

    // Runs history
    const rt = document.getElementById("ckRunsTable");
    const runs = d.runs || [];
    if (!runs.length) {
      rt.innerHTML = `<tr><td colspan="4" class="stat-sub">暂无历史签到记录</td></tr>`;
    } else {
      rt.innerHTML = runs.map(r => {
        const cls = r.status === "ok" ? "ok" : (r.status === "error" ? "err" : "warn");
        const svc = r.service === "bili" ? "Bilibili" : (r.service === "tieba" ? "百度贴吧" : "全部");
        return `
        <tr style="cursor:pointer" onclick="viewCheckinRunLog(${r.id})">
          <td class="mono tnum" style="font-size:11.5px;white-space:nowrap">${fmtTime(r.created_at)}</td>
          <td>${svc}</td>
          <td><span class="pill ${cls}">${esc(r.status)}</span></td>
          <td style="font-size:12px">${esc(r.summary || "")}</td>
        </tr>`;
      }).join("");
    }

    updateCheckinProgress(d.running, d.progress);
    if (d.running) {
      if (!_ckPollTimer) _ckPollTimer = setInterval(pollCheckinLog, 2000);
    } else if (_ckPollTimer) {
      clearInterval(_ckPollTimer);
      _ckPollTimer = null;
    }
  } catch (e) {
    toast(e.message, "err");
  }
}

function updateCheckinProgress(running, prog) {
  ["btnCkAll", "btnCkTieba", "btnCkBili"].forEach(id => {
    const b = document.getElementById(id);
    if (b) b.disabled = !!running;
  });
  const box = document.getElementById("ckProgBox");
  if (!prog) return;
  if (running) {
    box.style.display = "block";
    const pct = prog.total > 0 ? Math.min(99, Math.round((prog.done * 100) / prog.total)) : 18;
    document.getElementById("ckProgMsg").textContent = prog.message || "执行中...";
    document.getElementById("ckProgPct").textContent = `${pct}%`;
    document.getElementById("ckProgBar").style.width = `${pct}%`;
  } else {
    box.style.display = "none";
  }
  if ((prog.logs || []).length) {
    document.getElementById("ckLiveLog").textContent = prog.logs.join("\n");
  }
}

async function saveCheckinConfig() {
  const payload = {
    skip_on_cellular: document.getElementById("swCkSkipCell").checked,
    push_report: document.getElementById("swCkPush").checked,
    bili_enabled: document.getElementById("swBiliEn").checked,
    bili_time: document.getElementById("inBiliTime").value.trim(),
    bili_coin_target: Number(document.getElementById("inBiliCoins").value || 0),
    bili_coin_reserve: Number(document.getElementById("inBiliReserve").value || 0),
    bili_uid: document.getElementById("inBiliUid").value.trim(),
    bili_coin_like: document.getElementById("chkBiliLike").checked,
    bili_stop_coin_lv6: document.getElementById("chkBiliLv6").checked,
    bili_live_sign: document.getElementById("chkBiliLive").checked,
    bili_manga_sign: document.getElementById("chkBiliManga").checked,
    tieba_enabled: document.getElementById("swTiebaEn").checked,
    tieba_use_msign: document.getElementById("swTiebaMsign").checked,
    tieba_time: document.getElementById("inTiebaTime").value.trim(),
    tieba_delay_sec: Number(document.getElementById("inTiebaDelay").value || 2.0),
  };
  const bRaw = document.getElementById("inBiliRaw").value.trim();
  const bSess = document.getElementById("inBiliSess").value.trim();
  const bJct = document.getElementById("inBiliJct").value.trim();
  const tRaw = document.getElementById("inTiebaRaw").value.trim();
  const tBduss = document.getElementById("inTiebaBduss").value.trim();
  const tStok = document.getElementById("inTiebaStoken").value.trim();
  if (bRaw) payload.bili_cookie_raw = bRaw;
  if (bSess) payload.bili_sessdata = bSess;
  if (bJct) payload.bili_jct = bJct;
  if (tRaw) payload.tieba_cookie_raw = tRaw;
  if (tBduss) payload.tieba_bduss = tBduss;
  if (tStok) payload.tieba_stoken = tStok;

  await postAction("/api/checkin/config", payload);
  ["inBiliRaw", "inBiliSess", "inBiliJct", "inTiebaRaw", "inTiebaBduss", "inTiebaStoken"].forEach(id => {
    document.getElementById(id).value = "";
  });
  loadCheckin();
}

async function addBiliExtraAccount() {
  const label = document.getElementById("inBiliExLabel").value.trim() || "副账号";
  const sessdata = document.getElementById("inBiliExSess").value.trim();
  const jct = document.getElementById("inBiliExJct").value.trim();
  if (!sessdata || !jct) { toast("请填写副账号 SESSDATA 和 bili_jct", "err"); return; }
  await postAction("/api/checkin/config", { bili_extra_add: { label, sessdata, jct } });
  ["inBiliExLabel", "inBiliExSess", "inBiliExJct"].forEach(id => { document.getElementById(id).value = ""; });
  loadCheckin();
}

async function delBiliExtraAccount(id) {
  if (!confirm("确定移除该 B 站副账号？")) return;
  await postAction("/api/checkin/config", { bili_extra_delete: id });
  loadCheckin();
}

async function runCheckin(target) {
  try {
    const res = await api("/api/checkin/run", { method: "POST", body: { target, force: true } });
    toast(res.message || "签到任务已启动");
    if (!_ckPollTimer) _ckPollTimer = setInterval(pollCheckinLog, 2000);
    pollCheckinLog();
  } catch (e) {
    toast(e.message, "err");
  }
}

async function pollCheckinLog() {
  try {
    const { data } = await api("/api/checkin/log");
    updateCheckinProgress(data.running, data.progress);
    if (!data.running && _ckPollTimer) {
      clearInterval(_ckPollTimer);
      _ckPollTimer = null;
      loadCheckin();
    }
  } catch {}
}

async function viewCheckinRunLog(runId) {
  try {
    const { data } = await api(`/api/checkin/log?run_id=${runId}`);
    if (data && data.log_text) {
      document.getElementById("ckLiveLog").textContent = data.log_text;
      toast(`已加载第 #${runId} 次签到日志`);
    }
  } catch (e) {
    toast(e.message, "err");
  }
}

// ---------------- 13. Lightweight AI Agent (Codex) & Provider Management ----------------
let cachedProviders = [];
let currentTermMode = "agent";
let currentIntelMode = "market";

function switchTermMode(mode) {
  currentTermMode = mode;
  document.querySelectorAll("#termModeTabs .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.tmode === mode));
  document.getElementById("termPaneAgent").style.display = mode === "agent" ? "block" : "none";
  document.getElementById("termPaneShell").style.display = mode === "shell" ? "block" : "none";
  document.getElementById("termPaneProviders").style.display = mode === "providers" ? "block" : "none";
  if (mode === "shell") document.getElementById("inTermCmd")?.focus();
  else if (mode === "agent") document.getElementById("inAgentMsg")?.focus();
}

function populateModelSelect(selEl, prov, preferredModel) {
  if (!selEl) return;
  const models = [...(prov?.models || [])];
  if (preferredModel && !models.includes(preferredModel)) models.unshift(preferredModel);
  if (!models.length && prov?.default_model) models.push(prov.default_model);
  selEl.innerHTML = models.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join("");
  if (preferredModel) selEl.value = preferredModel;
  else if (prov?.default_model) selEl.value = prov.default_model;
}

async function loadAgent() {
  try {
    const { data } = await api("/api/agent/status");
    cachedProviders = data.providers || [];
    const cfg = data.config || {};

    // Populate Agent provider + model selects
    const pSel = document.getElementById("selAgentProv");
    if (pSel) {
      pSel.innerHTML = cachedProviders.map(p =>
        `<option value="${p.id}">${esc(p.name)}${p.has_key && p.base_url ? "" : " (待配置)"}</option>`
      ).join("");
      if (cfg.provider_id) pSel.value = String(cfg.provider_id);
      const activeProv = cachedProviders.find(p => String(p.id) === String(pSel.value)) || cachedProviders[0];
      populateModelSelect(document.getElementById("selAgentModel"), activeProv, cfg.model);
    }
    const efSel = document.getElementById("selAgentEffort");
    if (efSel && cfg.reasoning_effort) efSel.value = cfg.reasoning_effort;

    // Render messages
    renderAgentMessages(data.messages || []);

    // Render Git snapshots
    const gEl = document.getElementById("agentGitList");
    if (gEl) {
      const snaps = data.git_snapshots || [];
      gEl.innerHTML = snaps.length
        ? snaps.map(s => `<div><span class="pill" style="margin-right:6px">${esc(s.hash)}</span>${esc(s.date)} · ${esc(s.msg)}</div>`).join("")
        : "暂无配置修改快照（Agent 修改 /opt/ufi-automations 下的文件时会自动生成）";
    }

    // Render providers table
    renderProvidersTable();
  } catch (e) {
    toast(e.message, "err");
  }
}

function onAgentProvChange() {
  const pid = document.getElementById("selAgentProv").value;
  const prov = cachedProviders.find(p => String(p.id) === String(pid));
  populateModelSelect(document.getElementById("selAgentModel"), prov, prov?.default_model);
  saveAgentPrefs();
}

async function saveAgentPrefs() {
  try {
    await api("/api/agent/prefs", {
      method: "POST",
      body: {
        provider_id: Number(document.getElementById("selAgentProv").value || 0),
        model: document.getElementById("selAgentModel").value,
        reasoning_effort: document.getElementById("selAgentEffort").value,
      },
    });
  } catch {}
}

function renderAgentMessages(msgs) {
  const feed = document.getElementById("agentFeed");
  if (!feed) return;
  if (!msgs.length) {
    feed.innerHTML = `
      <div class="agent-msg assistant">
        <div class="agent-msg-head"><b>UFI-Agent (Codex 轻量运维模式)</b><span>就绪</span></div>
        <div class="agent-msg-body">你好！我可以直接读写棒子上的配置文件、执行安全 Shell 命令并自动 Git 快照。\n例如直接告诉我：「给 QQQM 加一个低于 260 美元的价格提醒」或「把每日行情推送改为早上 8:30」。</div>
      </div>`;
    return;
  }
  feed.innerHTML = msgs.map(m => {
    const isUser = m.role === "user";
    let extras = "";
    if (!isUser && m.reasoning) {
      extras += `<details class="agent-details"><summary>思考过程 (Reasoning · ${m.reasoning.length} 字)</summary><div class="agent-tool-item">${esc(m.reasoning)}</div></details>`;
    }
    const tcs = m.tool_calls || [];
    if (!isUser && tcs.length) {
      const items = tcs.map(t => `<div class="agent-tool-item"><b>#${t.step} ${esc(t.tool)}</b>(${esc(JSON.stringify(t.args || {}))})\n→ ${esc((t.result || "").slice(0, 420))}</div>`).join("");
      extras += `<details class="agent-details"><summary>已执行 ${tcs.length} 次本机工具调用</summary>${items}</details>`;
    }
    const meta = isUser ? fmtTime(m.created_at) : `${esc(m.model || "")} · ${m.tokens_in || 0}in/${m.tokens_out || 0}out · ${fmtTime(m.created_at)}`;
    return `
      <div class="agent-msg ${isUser ? "user" : "assistant"}">
        <div class="agent-msg-head"><b>${isUser ? "你" : "UFI-Agent"}</b><span>${meta}</span></div>
        ${extras}
        <div class="agent-msg-body">${esc(m.content || "")}</div>
      </div>`;
  }).join("");
  feed.scrollTop = feed.scrollHeight;
}

function quickAgentPrompt(text) {
  const inp = document.getElementById("inAgentMsg");
  if (inp) {
    inp.value = text;
    sendAgentMsg();
  }
}

function onAgentKey(e) {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendAgentMsg();
  }
}

async function sendAgentMsg() {
  const inp = document.getElementById("inAgentMsg");
  const btn = document.getElementById("btnAgentSend");
  const msg = (inp?.value || "").trim();
  if (!msg) return;
  inp.value = "";
  btn.disabled = true;

  // Optimistic append
  const feed = document.getElementById("agentFeed");
  feed.insertAdjacentHTML("beforeend", `
    <div class="agent-msg user"><div class="agent-msg-head"><b>你</b><span>刚刚</span></div><div class="agent-msg-body">${esc(msg)}</div></div>
    <div class="agent-msg assistant" id="agentPendingMsg"><div class="agent-msg-head"><b>UFI-Agent</b><span>思考与调用工具中...</span></div><div class="agent-msg-body">正在执行，请稍候...</div></div>
  `);
  feed.scrollTop = feed.scrollHeight;

  try {
    await api("/api/agent/chat", {
      method: "POST",
      body: {
        message: msg,
        provider_id: Number(document.getElementById("selAgentProv").value || 0) || null,
        model: document.getElementById("selAgentModel").value,
        reasoning_effort: document.getElementById("selAgentEffort").value,
      },
    });
    await loadAgent();
  } catch (e) {
    document.getElementById("agentPendingMsg")?.remove();
    toast(e.message, "err");
  } finally {
    btn.disabled = false;
  }
}

async function compactAgent() {
  try {
    toast("正在压缩对话上下文...");
    const res = await api("/api/agent/compact", { method: "POST", body: {} });
    toast(res.message || "压缩完成");
    loadAgent();
  } catch (e) {
    toast(e.message, "err");
  }
}

async function resetAgent() {
  await postAction("/api/agent/reset", {});
  loadAgent();
}

async function rollbackAgent() {
  if (!confirm("确定回滚最近一次 /opt/ufi-automations 配置变更？")) return;
  await postAction("/api/agent/rollback", {});
  loadAgent();
}

function renderProvidersTable() {
  const tb = document.getElementById("provTable");
  if (!tb) return;
  if (!cachedProviders.length) {
    tb.innerHTML = `<tr><td colspan="4" class="stat-sub">尚未配置 AI 服务商</td></tr>`;
    return;
  }
  tb.innerHTML = cachedProviders.map(p => {
    const keyPill = p.has_key
      ? `<span class="pill ok mono">${esc(p.api_key_masked)}</span>`
      : `<span class="pill warn">未填 Key</span>`;
    const directPill = p.direct_only ? ` <span class="pill" style="font-size:10.5px">国内直连</span>` : "";
    const urlTxt = p.base_url ? `<span class="mono" style="font-size:11.5px;word-break:break-all">${esc(p.base_url)}</span>` : `<span class="pill warn">待填 Base URL</span>`;
    return `
      <tr>
        <td><b>${esc(p.name)}</b>${directPill}<br><span class="stat-sub mono">${esc(p.default_model || "-")} (${(p.models || []).length}模型)</span></td>
        <td>${urlTxt}</td>
        <td>${keyPill}</td>
        <td>
          <div class="row" style="gap:4px">
            <button class="btn btn-sm" onclick="fetchProvModels(${p.id})">拉取</button>
            <button class="btn btn-sm" onclick="editProvider(${p.id})">编辑</button>
            <button class="btn btn-sm btn-danger" onclick="deleteProvider(${p.id})">删</button>
          </div>
        </td>
      </tr>`;
  }).join("");
}

function resetProvForm() {
  document.getElementById("provFormTitle").textContent = "新增 / 编辑 AI 服务商";
  document.getElementById("inProvId").value = "";
  document.getElementById("inProvName").value = "";
  document.getElementById("inProvType").value = "openai";
  document.getElementById("inProvUrl").value = "";
  document.getElementById("inProvKey").value = "";
  document.getElementById("inProvDefModel").value = "";
  document.getElementById("inProvModels").value = "";
  const chkD = document.getElementById("chkProvDirect");
  if (chkD) chkD.checked = false;
}

function editProvider(id) {
  const p = cachedProviders.find(x => x.id === id);
  if (!p) return;
  document.getElementById("provFormTitle").textContent = `编辑服务商：${p.name}`;
  document.getElementById("inProvId").value = String(p.id);
  document.getElementById("inProvName").value = p.name || "";
  document.getElementById("inProvType").value = p.provider_type || "openai";
  document.getElementById("inProvUrl").value = p.base_url || "";
  document.getElementById("inProvKey").value = "";
  document.getElementById("inProvDefModel").value = p.default_model || "";
  document.getElementById("inProvModels").value = (p.models || []).join(", ");
  const chkD = document.getElementById("chkProvDirect");
  if (chkD) chkD.checked = !!p.direct_only;
}

async function saveProvider() {
  const idVal = document.getElementById("inProvId").value.trim();
  const body = {
    id: idVal ? Number(idVal) : null,
    name: document.getElementById("inProvName").value.trim(),
    provider_type: document.getElementById("inProvType").value,
    base_url: document.getElementById("inProvUrl").value.trim(),
    api_key: document.getElementById("inProvKey").value.trim(),
    default_model: document.getElementById("inProvDefModel").value.trim(),
    models: document.getElementById("inProvModels").value.trim(),
    direct_only: !!document.getElementById("chkProvDirect")?.checked,
  };
  await postAction("/api/agent/providers", body);
  resetProvForm();
  await loadAgent();
}

async function deleteProvider(id) {
  if (!confirm("确定删除该 AI 服务商？")) return;
  try {
    await api(`/api/agent/providers/${id}`, { method: "DELETE" });
    toast("已删除");
    loadAgent();
  } catch (e) { toast(e.message, "err"); }
}

async function fetchProvModels(id) {
  try {
    toast("正在在线拉取模型列表...");
    const res = await api(`/api/agent/providers/${id}/models`, { method: "POST" });
    toast(res.message || "模型列表已更新");
    await loadAgent();
  } catch (e) { toast(e.message, "err"); }
}

// ---------------- 14. Market Monitor & AI Tech Frontier News Brief ----------------
function switchIntelMode(mode) {
  currentIntelMode = mode;
  document.querySelectorAll("#intelModeTabs .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.imode === mode));
  document.getElementById("intelPaneMarket").style.display = mode === "market" ? "block" : "none";
  document.getElementById("intelPaneNews").style.display = mode === "news" ? "block" : "none";
}

function renderSimpleMd(md) {
  const lines = String(md || "").split(/\r?\n/);
  let out = [];
  let inUl = false;
  const inline = (s) => esc(s)
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
  for (const raw of lines) {
    const ln = raw.trim();
    if (!ln) { if (inUl) { out.push("</ul>"); inUl = false; } continue; }
    if (ln.startsWith("### ")) { if (inUl) { out.push("</ul>"); inUl = false; } out.push(`<h4>${inline(ln.slice(4))}</h4>`); }
    else if (ln.startsWith("## ")) { if (inUl) { out.push("</ul>"); inUl = false; } out.push(`<h3>${inline(ln.slice(3))}</h3>`); }
    else if (ln.startsWith("# ")) { if (inUl) { out.push("</ul>"); inUl = false; } out.push(`<h2>${inline(ln.slice(2))}</h2>`); }
    else if (/^[-*•]\s+/.test(ln)) {
      if (!inUl) { out.push("<ul>"); inUl = true; }
      out.push(`<li>${inline(ln.replace(/^[-*•]\s+/, ""))}</li>`);
    } else {
      if (inUl) { out.push("</ul>"); inUl = false; }
      out.push(`<p>${inline(ln)}</p>`);
    }
  }
  if (inUl) out.push("</ul>");
  return out.join("\n");
}

async function loadIntel() {
  try {
    const [mRes, nRes, aRes] = await Promise.all([
      api("/api/market/status"),
      api("/api/news/status"),
      api("/api/agent/status"),
    ]);
    cachedProviders = aRes.data.providers || [];
    renderMarketView(mRes.data);
    renderNewsView(nRes.data);
  } catch (e) {
    toast(e.message, "err");
  }
}

function fmtUsd(v) {
  const n = Number(v || 0);
  if (n >= 10000) return `$${n.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  if (n >= 1000) return `$${n.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}`;
  return `$${n.toFixed(2)}`;
}

let cachedMarketItems = [];
let mktRangeDays = 30;

function setMktRange(days) {
  mktRangeDays = days;
  document.querySelectorAll("#mktRangeTabs .seg-btn").forEach(b =>
    b.classList.toggle("active", Number(b.dataset.days) === days)
  );
  renderMarketSvgCharts();
}

function renderMarketSvgCharts() {
  const grid = document.getElementById("mktSvgGrid");
  if (!grid) return;
  const chartItems = cachedMarketItems.filter(it => it.chart && (it.series || []).length >= 2);
  if (!chartItems.length) {
    grid.innerHTML = "";
    return;
  }

  const W = 460, H = 176;
  const padL = 56, padR = 12, padT = 14, padB = 24;
  const pw = W - padL - padR, ph = H - padT - padB;

  grid.innerHTML = chartItems.map((it, idx) => {
    const allPts = it.series || [];
    const pts = allPts.slice(-Math.min(allPts.length, mktRangeDays));
    const vals = pts.map(p => Number(p.close));
    const vmin = Math.min(...vals), vmax = Math.max(...vals);
    const span = (vmax - vmin) > 1e-6 ? (vmax - vmin) : Math.max(Math.abs(vmax) * 0.02, 1);
    const lo = vmin - span * 0.10, hi = vmax + span * 0.10, rng = hi - lo;

    const firstP = vals[0], lastP = vals[vals.length - 1];
    const rangePct = firstP > 0 ? ((lastP - firstP) / firstP * 100) : 0;
    const isUp = rangePct >= 0;
    const stroke = isUp ? "#10b981" : "#ef4444";
    const gradId = `mktGrad_${idx}_${mktRangeDays}`;

    const coords = pts.map((p, i) => {
      const x = padL + (pw * i / Math.max(1, pts.length - 1));
      const y = padT + ph - ((Number(p.close) - lo) / rng) * ph;
      return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)), day: p.day, close: Number(p.close) };
    });

    const linePath = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x},${c.y}`).join(" ");
    const areaPath = `${linePath} L${coords[coords.length - 1].x},${padT + ph} L${coords[0].x},${padT + ph} Z`;

    const gridLines = [0, 1, 2, 3].map(g => {
      const gy = Number((padT + ph * g / 3).toFixed(1));
      const gv = hi - rng * g / 3;
      return `
        <line x1="${padL}" y1="${gy}" x2="${W - padR}" y2="${gy}" stroke="var(--border)" stroke-dasharray="3 3" stroke-width="1"/>
        <text x="${padL - 6}" y="${gy + 3.5}" text-anchor="end" fill="var(--muted)" font-size="10" font-family="var(--font-mono)">${esc(fmtUsd(gv))}</text>`;
    }).join("");

    const d0 = pts[0].day.slice(5);
    const dm = pts[Math.floor(pts.length / 2)].day.slice(5);
    const d1 = pts[pts.length - 1].day.slice(5);
    const lastC = coords[coords.length - 1];
    const c1Cls = it.change_1d_pct >= 0 ? "trend-up" : "trend-dn";
    const crCls = isUp ? "trend-up" : "trend-dn";
    const s1 = `${it.change_1d_pct >= 0 ? "+" : ""}${it.change_1d_pct}%`;
    const sr = `${rangePct >= 0 ? "+" : ""}${rangePct.toFixed(2)}%`;

    return `
      <div class="svg-chart-card" data-cidx="${idx}">
        <div class="svg-chart-top">
          <div>
            <div class="svg-chart-sym">${esc(it.short || it.symbol)} <span class="stat-sub" style="font-weight:400">${esc(it.category === "crypto" ? "Binance" : "US ETF")}</span></div>
            <div class="svg-chart-price tnum">${fmtUsd(it.price)}</div>
          </div>
          <div style="text-align:right">
            <div style="font-size:12px" class="tnum"><span class="${c1Cls}">1D ${s1}</span> · <span class="${crCls}">${pts.length}D ${sr}</span></div>
            <div class="svg-chart-hover" id="svgHover_${idx}">H ${fmtUsd(vmax)} · L ${fmtUsd(vmin)}</div>
          </div>
        </div>
        <svg class="svg-chart-canvas" viewBox="0 0 ${W} ${H}" data-cidx="${idx}">
          <defs>
            <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="${stroke}" stop-opacity="0.26"/>
              <stop offset="100%" stop-color="${stroke}" stop-opacity="0.01"/>
            </linearGradient>
          </defs>
          ${gridLines}
          <path d="${areaPath}" fill="url(#${gradId})"/>
          <path d="${linePath}" fill="none" stroke="${stroke}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>
          <line id="svgCross_${idx}" x1="${lastC.x}" y1="${padT}" x2="${lastC.x}" y2="${padT + ph}" stroke="var(--muted)" stroke-dasharray="2 2" stroke-width="1" opacity="0"/>
          <circle id="svgDot_${idx}" cx="${lastC.x}" cy="${lastC.y}" r="3.8" fill="${stroke}" stroke="var(--bg-card)" stroke-width="1.6"/>
          <text x="${padL}" y="${H - 6}" text-anchor="start" fill="var(--muted)" font-size="10" font-family="var(--font-mono)">${esc(d0)}</text>
          <text x="${padL + pw / 2}" y="${H - 6}" text-anchor="middle" fill="var(--muted)" font-size="10" font-family="var(--font-mono)">${esc(dm)}</text>
          <text x="${W - padR}" y="${H - 6}" text-anchor="end" fill="var(--muted)" font-size="10" font-family="var(--font-mono)">${esc(d1)}</text>
        </svg>
      </div>`;
  }).join("");

  // Bind ultra-lightweight hover/touch crosshair inspector per SVG card
  chartItems.forEach((it, idx) => {
    const svg = grid.querySelector(`svg[data-cidx="${idx}"]`);
    if (!svg) return;
    const allPts = it.series || [];
    const pts = allPts.slice(-Math.min(allPts.length, mktRangeDays));
    const vals = pts.map(p => Number(p.close));
    const vmin = Math.min(...vals), vmax = Math.max(...vals);
    const span = (vmax - vmin) > 1e-6 ? (vmax - vmin) : Math.max(Math.abs(vmax) * 0.02, 1);
    const lo = vmin - span * 0.10, hi = vmax + span * 0.10, rng = hi - lo;
    const defTxt = `H ${fmtUsd(vmax)} · L ${fmtUsd(vmin)}`;
    const hovEl = document.getElementById(`svgHover_${idx}`);
    const dotEl = document.getElementById(`svgDot_${idx}`);
    const crossEl = document.getElementById(`svgCross_${idx}`);

    const updatePoint = (clientX) => {
      const rect = svg.getBoundingClientRect();
      const relX = ((clientX - rect.left) / Math.max(1, rect.width)) * W;
      const frac = Math.max(0, Math.min(1, (relX - padL) / pw));
      const i = Math.round(frac * (pts.length - 1));
      const p = pts[i];
      if (!p) return;
      const cx = (padL + (pw * i / Math.max(1, pts.length - 1))).toFixed(1);
      const cy = (padT + ph - ((Number(p.close) - lo) / rng) * ph).toFixed(1);
      const pctFromStart = vals[0] > 0 ? ((Number(p.close) - vals[0]) / vals[0] * 100) : 0;
      dotEl.setAttribute("cx", cx);
      dotEl.setAttribute("cy", cy);
      crossEl.setAttribute("x1", cx);
      crossEl.setAttribute("x2", cx);
      crossEl.setAttribute("opacity", "0.75");
      hovEl.textContent = `${p.day} · ${fmtUsd(p.close)} (${pctFromStart >= 0 ? "+" : ""}${pctFromStart.toFixed(2)}%)`;
    };
    const resetPoint = () => {
      const lastI = pts.length - 1;
      const lx = (padL + pw).toFixed(1);
      const ly = (padT + ph - ((vals[lastI] - lo) / rng) * ph).toFixed(1);
      dotEl.setAttribute("cx", lx);
      dotEl.setAttribute("cy", ly);
      crossEl.setAttribute("opacity", "0");
      hovEl.textContent = defTxt;
    };
    svg.addEventListener("mousemove", e => updatePoint(e.clientX));
    svg.addEventListener("mouseleave", resetPoint);
    svg.addEventListener("touchmove", e => { if (e.touches[0]) updatePoint(e.touches[0].clientX); }, { passive: true });
    svg.addEventListener("touchend", resetPoint);
  });
}

function renderMarketView(d) {
  const st = d.settings || {};
  document.getElementById("swMktEn").checked = !!st.market_enabled;
  document.getElementById("swMktEmail").checked = !!st.market_push_email;
  document.getElementById("swIntelSkipCell").checked = !!st.intel_skip_on_cellular;
  document.getElementById("inMktTime").value = st.market_schedule_time || "08:10";
  document.getElementById("inMktAlertMin").value = st.market_alert_interval_min || 30;
  document.getElementById("txtMktJson").value = JSON.stringify(d.watch_config || {}, null, 2);

  const last = d.last || {};
  cachedMarketItems = last.items || [];
  const items = cachedMarketItems.filter(x => x.chart).slice(0, 4);
  if (items.length) {
    document.getElementById("mktKpiGrid").innerHTML = items.map(it => {
      const c1 = it.change_1d_pct >= 0 ? "trend-up" : "trend-dn";
      const c30 = it.change_30d_pct >= 0 ? "trend-up" : "trend-dn";
      const s1 = `${it.change_1d_pct >= 0 ? "+" : ""}${it.change_1d_pct}%`;
      const s30 = `${it.change_30d_pct >= 0 ? "+" : ""}${it.change_30d_pct}%`;
      return `
        <div class="card kpi-card">
          <div class="kpi-head"><span>${esc(it.short || it.symbol)}</span><span class="${c1} tnum" style="font-size:12px">1D ${s1}</span></div>
          <div class="stat-val tnum">${fmtUsd(it.price)}</div>
          <div class="stat-sub tnum">30D <span class="${c30}">${s30}</span> · ${esc(it.last_day || "")}</div>
        </div>`;
    }).join("");
  }

  const divs = last.dividends || [];
  const divEl = document.getElementById("mktDivBanner");
  if (divs.length) {
    divEl.innerHTML = divs.map(dv => {
      const cls = dv.days_until <= 3 ? "warn" : "ok";
      const lastS = dv.last_div_date ? `上次除息 ${dv.last_div_date} ($${Number(dv.last_div_amount).toFixed(4)})` : "无历史派息";
      return `<div class="row-between" style="padding:8px 10px;border:1px solid var(--border);border-radius:var(--radius-sm);margin-bottom:6px">
        <div><b>${esc(dv.label)}</b> · ${lastS} · 预计下次除息 <b class="mono">${esc(dv.next_ex_date)}</b></div>
        <span class="pill ${cls}">距除息 ${dv.days_until} 天</span>
      </div>`;
    }).join("");
  } else if (last.updated_str) {
    divEl.textContent = `最近更新：${last.updated_str}`;
  }

  renderMarketSvgCharts();

  const rt = document.getElementById("mktRunsTable");
  const runs = d.runs || [];
  rt.innerHTML = runs.length ? runs.map(r => `
    <tr>
      <td class="mono tnum" style="font-size:11px;white-space:nowrap">${fmtTime(r.created_at)}</td>
      <td>${r.service === "market_alert" ? "提醒检查" : "每日简报"}</td>
      <td><span class="pill ${r.status === "ok" ? "ok" : "err"}">${esc(r.status)}</span></td>
      <td style="font-size:12px">${esc(r.summary || "")}</td>
    </tr>`).join("") : `<tr><td colspan="4" class="stat-sub">暂无执行记录</td></tr>`;
}

async function saveMarketConfig() {
  let watchCfg = null;
  try {
    watchCfg = JSON.parse(document.getElementById("txtMktJson").value);
  } catch (e) {
    toast(`market_watch.json 格式错误: ${e.message}`, "err");
    return;
  }
  await postAction("/api/market/config", {
    market_enabled: document.getElementById("swMktEn").checked,
    market_push_email: document.getElementById("swMktEmail").checked,
    intel_skip_on_cellular: document.getElementById("swIntelSkipCell").checked,
    market_schedule_time: document.getElementById("inMktTime").value.trim(),
    market_alert_interval_min: Number(document.getElementById("inMktAlertMin").value || 30),
    watch_config: watchCfg,
  });
  loadIntel();
}

async function runMarket(sendReport, alertsOnly) {
  const b1 = document.getElementById("btnMktRun");
  const b2 = document.getElementById("btnMktAlerts");
  b1.disabled = true; b2.disabled = true;
  try {
    toast(alertsOnly ? "正在检查价格/除息提醒..." : "正在拉取行情并绘制 30 日走势图...");
    const res = await api("/api/market/run", { method: "POST", body: { send_report: sendReport, alerts_only: alertsOnly } });
    toast(res.message || "行情更新完成");
    await loadIntel();
  } catch (e) {
    toast(e.message, "err");
  } finally {
    b1.disabled = false; b2.disabled = false;
  }
}

function renderNewsView(d) {
  const st = d.settings || {};
  document.getElementById("swNewsEn").checked = !!st.news_enabled;
  document.getElementById("swNewsEmail").checked = !!st.news_push_email;
  document.getElementById("inNewsTime").value = st.news_schedule_time || "08:15";
  document.getElementById("selNewsWin").value = String(st.news_window_days || 1);
  document.getElementById("selNewsEffort").value = st.news_reasoning_effort || "off";
  document.getElementById("txtNewsJson").value = JSON.stringify(d.feeds_config || {}, null, 2);

  const pSel = document.getElementById("selNewsProv");
  if (pSel) {
    pSel.innerHTML = `<option value="0">自动选用首个可用服务商</option>` + cachedProviders.map(p =>
      `<option value="${p.id}">${esc(p.name)}</option>`
    ).join("");
    pSel.value = String(st.news_provider_id || 0);
    onNewsProvChange(st.news_model || "deepseek-chat");
  }

  const last = d.last || {};
  if (last.report_md) {
    document.getElementById("newsMetaBadge").textContent = `${last.window_label || ""} · ${last.updated_str || ""}`;
    document.getElementById("newsLastCost").textContent = `上次：${last.model || "-"} (${last.tokens_in || 0} in / ${last.tokens_out || 0} out tokens)`;
    document.getElementById("newsPreview").innerHTML = renderSimpleMd(last.report_md);
  } else {
    document.getElementById("newsMetaBadge").textContent = "尚未生成";
  }

  const rt = document.getElementById("newsRunsTable");
  const runs = d.runs || [];
  rt.innerHTML = runs.length ? runs.map(r => `
    <tr>
      <td class="mono tnum" style="font-size:11px;white-space:nowrap">${fmtTime(r.created_at)}</td>
      <td><span class="pill ${r.status === "ok" ? "ok" : "err"}">${esc(r.status)}</span></td>
      <td style="font-size:12px">${esc(r.summary || "")}</td>
    </tr>`).join("") : `<tr><td colspan="3" class="stat-sub">暂无执行记录</td></tr>`;
}

function onNewsProvChange(preferModel) {
  const pid = Number(document.getElementById("selNewsProv").value || 0);
  const prov = cachedProviders.find(p => p.id === pid) || cachedProviders[0];
  populateModelSelect(document.getElementById("selNewsModel"), prov, preferModel || "deepseek-chat");
}

async function saveNewsConfig() {
  let feedsCfg = null;
  try {
    feedsCfg = JSON.parse(document.getElementById("txtNewsJson").value);
  } catch (e) {
    toast(`news_feeds.json 格式错误: ${e.message}`, "err");
    return;
  }
  await postAction("/api/news/config", {
    news_enabled: document.getElementById("swNewsEn").checked,
    news_push_email: document.getElementById("swNewsEmail").checked,
    news_schedule_time: document.getElementById("inNewsTime").value.trim(),
    news_window_days: Number(document.getElementById("selNewsWin").value || 1),
    news_provider_id: Number(document.getElementById("selNewsProv").value || 0),
    news_model: document.getElementById("selNewsModel").value,
    news_reasoning_effort: document.getElementById("selNewsEffort").value,
    feeds_config: feedsCfg,
  });
  loadIntel();
}

async function runNews(winDays) {
  const b1 = document.getElementById("btnNews1d");
  const b2 = document.getElementById("btnNews3d");
  b1.disabled = true; b2.disabled = true;
  try {
    toast(`正在采集权威 AI 科技源（${winDays === 1 ? "今日" : "近三天"}）并生成低成本摘要...`);
    const res = await api("/api/news/run", { method: "POST", body: { window_days: winDays, send_email: true } });
    toast(res.message || "AI 科技前沿简报已生成并入队推送");
    await loadIntel();
  } catch (e) {
    toast(e.message, "err");
  } finally {
    b1.disabled = false; b2.disabled = false;
  }
}

// Init
(async function init() {
  const savedMode = localStorage.getItem("ufi_theme_mode") || "auto";
  applyTheme(savedMode, false);
  // Zero periodic polling: wake once at exact next sunrise/sunset, plus instant re-check on tab focus
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && (localStorage.getItem("ufi_theme_mode") || "auto") === "auto") {
      applyTheme("auto", false);
    }
  });
  document.querySelectorAll("[data-tab]").forEach(btn => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  renderChannelFields({});
  try {
    const { data } = await api("/api/auth/status");
    if (data.auth_enabled && !data.logged_in) {
      document.getElementById("loginModal").classList.add("show");
    } else {
      loadDashboard();
      loadDashRuntime();
    }
  } catch {
    document.getElementById("loginModal").classList.add("show");
  }
  setInterval(() => { if (currentTab === "dash" && !document.hidden) { loadDashboard(); loadDashRuntime(); } }, 8000);
})();

// ---------------- 15. Dashboard Schedule Forecast & Service/Process Manager ----------------
function switchDashProcMode(mode) {
  document.querySelectorAll("#dashProcTabs .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.pmode === mode));
  const sw = document.getElementById("dashSvcWrap");
  const pw = document.getElementById("dashProcWrap");
  if (sw) sw.style.display = mode === "svc" ? "block" : "none";
  if (pw) pw.style.display = mode === "proc" ? "block" : "none";
}

async function loadDashRuntime() {
  try {
    const hrs = Number(document.getElementById("selDashHours")?.value || 24);
    const { data } = await api(`/api/system/runtime?hours=${hrs}`);
    // 1. Upcoming Schedule Table
    const st = document.getElementById("dashSchedTable");
    if (st) {
      const list = data.upcoming || [];
      st.innerHTML = list.length ? list.map(it => {
        const badge = it.running
          ? `<span class="pill ok">运行中</span>`
          : (it.muted ? `<span class="pill warn">蜂窝静音</span>` : `<span class="pill">待执行</span>`);
        return `<tr>
          <td class="mono tnum" style="white-space:nowrap;font-size:12px">${esc(it.next_str)}</td>
          <td class="mono tnum" style="white-space:nowrap;font-size:12px;color:var(--muted)">${esc(it.countdown)}</td>
          <td style="font-size:12.5px">${esc(it.name)}</td>
          <td>${badge}</td>
        </tr>`;
      }).join("") : `<tr><td colspan="4" class="stat-sub">未来 ${hrs} 小时内暂无定时计划任务</td></tr>`;
    }

    // 2. Live On-Demand Tasks Chips
    const atEl = document.getElementById("dashActiveTasks");
    if (atEl) {
      atEl.innerHTML = (data.active_tasks || []).map(t =>
        `<span class="pill ${t.running ? "ok" : ""}" title="${esc(t.detail)}">${esc(t.name)}：${t.running ? "运行中" : "空闲"}</span>`
      ).join("");
    }

    // 3. Services Table
    const svt = document.getElementById("dashSvcTable");
    if (svt) {
      svt.innerHTML = (data.services || []).map(s => {
        const isAct = s.state === "active";
        const cls = isAct ? "ok" : (s.state === "failed" ? "err" : "");
        let btns = `<span class="stat-sub">-</span>`;
        if (s.perm === "restart_only") {
          btns = `<button class="btn btn-sm" onclick="ctrlService('${esc(s.unit)}','restart')">重启</button>`;
        } else if (s.perm === "manage") {
          btns = `<div class="row" style="gap:4px">
            <button class="btn btn-sm" onclick="ctrlService('${esc(s.unit)}','restart')">重启</button>
            <button class="btn btn-sm" onclick="ctrlService('${esc(s.unit)}','${isAct ? "stop" : "start"}')">${isAct ? "停" : "启"}</button>
          </div>`;
        }
        return `<tr>
          <td><b>${esc(s.label)}</b><br><span class="stat-sub mono">${esc(s.unit)}${s.pid ? ` · PID ${s.pid}` : ""}</span></td>
          <td><span class="pill ${cls}">${esc(s.state === "active" ? "运行中" : s.sub || s.state)}</span></td>
          <td class="mono tnum" style="white-space:nowrap">${s.rss_mb} MB</td>
          <td>${btns}</td>
        </tr>`;
      }).join("");
    }

    // 4. Top Processes Table
    const pt = document.getElementById("dashProcTable");
    if (pt) {
      pt.innerHTML = (data.top_procs || []).map(p => `<tr>
        <td class="mono tnum" style="font-size:11.5px">${p.pid}</td>
        <td><b class="mono" style="font-size:12px">${esc(p.comm)}</b><br><span class="stat-sub mono" style="font-size:10.5px">${esc(p.cmd)}</span></td>
        <td class="mono tnum">${p.cpu_pct}%</td>
        <td class="mono tnum" style="white-space:nowrap">${p.rss_mb} MB</td>
      </tr>`).join("");
    }
  } catch {}
}

async function ctrlService(unit, action) {
  if (!confirm(`确定对服务 ${unit} 执行 ${action}？`)) return;
  await postAction("/api/system/service", { unit, action }, `正在对 ${unit} 执行 ${action}...`);
  setTimeout(loadDashRuntime, 1500);
}
