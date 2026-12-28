"use strict";
/* Dashboard Home — frontend vanilla, nessuna dipendenza. */

const $ = (sel) => document.querySelector(sel);
const track = $("#track");
let navButtons = [];
let HASHES = ["#home"];
let page = 0;
const initialHash = location.hash;
const VIEW_LABELS = {home:"Home", lago_aria:"Lago", fine_settimana:"Meteo",
  webcam:"Webcam", cielo:"Cielo", stelle:"Stelle", calendario:"Calendario", attivita:"Attività", config:"Config"};
let webcamIndex = 0;
let webcamCount = 0;
let webcamPaused = false;
let webcamTimer = null;
let webcamRender = null;
let pictureActive = false;
/* Avviso generale "Dashboard non risponde": solo se anche il
   controllo salute /api/health fallisce. Una fonte dati lenta o
   una pagina che non si disegna non dichiarano morta la dashboard:
   dati precedenti restano a schermo e si riprova ogni 15 secondi. */
const DASHBOARD_RETRY_SECONDS = 15;
let hasLoadedState = false;
let dashboardError = false;
let dashboardErrorDismissed = initialHash === "#config";
let dashboardRetryTimer = null;
let loadStateInFlight = false;
function webcamSeconds() {
  const base = Math.min(120, Math.max(5, config?.display?.auto_slide_seconds ?? 15));
  return pictureActive ? Math.max(20, base) : base;
}
function scheduleWebcamCarousel() {
  clearTimeout(webcamTimer);
  if (HASHES[page] !== "#webcam" || webcamPaused || webcamCount < 2) return;
  webcamTimer = setTimeout(() => {
    webcamIndex = (webcamIndex + 1) % webcamCount;
    if (webcamRender) webcamRender();
    scheduleWebcamCarousel();
  }, webcamSeconds() * 1000);
}

/* ---------- Aggiornamento dal touch: fasi visibili, niente attesa muta ----------
   Lo script scrive fase ed esito in data/update-status.json; qui li
   leggiamo da /api/update/status ogni secondo e mostriamo i secondi
   trascorsi. Attesa totale 180 secondi: scaduta, il pulsante torna
   attivo e l'istruzione dice esattamente cosa toccare. */
const UPDATE_TOTAL_SECONDS = 180;
const UPDATE_PHASE_LABELS = {
  starting: "Preparo l'aggiornamento",
  downloading: "Scarico da GitHub",
  restarting: "Riavvio servizio",
  waiting: "Aspetto che torni",
  success: "Aggiornamento riuscito",
  error: "Aggiornamento non riuscito",
  idle: "Nessun aggiornamento in corso",
};
let updatePolling = false;
const sleepMs = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
function secondsText(n) { return n === 1 ? "1 secondo" : n + " secondi"; }
function renderUpdateLog(logEl, lines) {
  if (!logEl) return;
  const pre = logEl.querySelector("pre");
  if (!lines || !lines.length) { logEl.hidden = true; return; }
  if (pre) pre.textContent = lines.join("\n");
  logEl.hidden = false;
  // Ultime righe subito visibili, le precedenti scorrono col dito.
  if (pre) requestAnimationFrame(() => { pre.scrollTop = pre.scrollHeight; });
}
function updatePhaseText(status, elapsed, unreachable) {
  const label = (status && (status.label || UPDATE_PHASE_LABELS[status.phase]))
    || UPDATE_PHASE_LABELS.starting;
  let detail = (status && status.message) || "";
  if (detail.startsWith(label)) {
    detail = detail.slice(label.length).replace(/^[\s:.\u2014-]+/, "");
    if (detail) detail = detail.charAt(0).toUpperCase() + detail.slice(1);
  }
  let text = label + " \u00b7 " + secondsText(elapsed);
  if (unreachable) {
    text += " \u2014 la dashboard non risponde: \u00e8 normale durante il "
      + "riavvio, continuo a controllare.";
  } else if (detail) {
    text += " \u2014 " + detail;
  }
  return text;
}
async function fetchUpdateStatus() {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 2500);
  try {
    const res = await fetch("/api/update/status",
      { cache: "no-store", signal: ctrl.signal });
    if (!res.ok) throw new Error("stato non disponibile");
    return await res.json();
  } finally { clearTimeout(timer); }
}
async function pollDashboardUpdate({ button, result, logEl }) {
  const startedAt = Date.now();
  let lastStatus = null;
  while (true) {
    const elapsed = Math.floor((Date.now() - startedAt) / 1000);
    if (elapsed >= UPDATE_TOTAL_SECONDS) break;
    let unreachable = false;
    try {
      lastStatus = await fetchUpdateStatus();
    } catch { unreachable = true; }
    const nowElapsed = Math.floor((Date.now() - startedAt) / 1000);
    if (lastStatus) renderUpdateLog(logEl, lastStatus.log_tail);
    if (!unreachable && lastStatus && lastStatus.phase === "success") {
      result.textContent = "\u2713 " + lastStatus.message
        + " Ricarico la pagina tra 4 secondi per mostrare la nuova versione.";
      await sleepMs(4000);
      location.reload();
      return;
    }
    if (!unreachable && lastStatus && lastStatus.phase === "error") {
      result.textContent = "\u2717 " + lastStatus.message
        + "\nIl pulsante di aggiornamento \u00e8 di nuovo attivo: puoi "
        + "riprovare da qui, oppure uscire al desktop e toccare "
        + "\u00abAggiorna Dashboard Home\u00bb.";
      button.disabled = false;
      return;
    }
    result.textContent = updatePhaseText(
      unreachable && lastStatus && lastStatus.phase !== "waiting"
        ? { phase: "waiting", label: UPDATE_PHASE_LABELS.waiting }
        : lastStatus,
      nowElapsed, unreachable);
    await sleepMs(1000);
  }
  // Scadenza: mai pulsante bloccato in silenzio.
  try {
    lastStatus = await fetchUpdateStatus();
    renderUpdateLog(logEl, lastStatus.log_tail);
  } catch { /* dashboard ancora gi\u00f9: vale l'istruzione qui sotto */ }
  const lastPhase = lastStatus
    ? (lastStatus.label || UPDATE_PHASE_LABELS[lastStatus.phase] || "sconosciuta")
    : "sconosciuta";
  result.textContent = "\u2717 Sono passati " + UPDATE_TOTAL_SECONDS
    + " secondi e non ho ancora un esito (ultima fase vista: " + lastPhase
    + "). Il pulsante \u00e8 di nuovo attivo: tocca di nuovo la verifica "
    + "degli aggiornamenti; se dice che la dashboard \u00e8 aggiornata, "
    + "chiudi e riapri Dashboard Home dal desktop, se segnala ancora "
    + "l'aggiornamento riprova da qui. Se la dashboard non risponde "
    + "pi\u00f9, esci al desktop e tocca \u00abAggiorna Dashboard Home\u00bb; "
    + "se anche cos\u00ec non torna, riavvia il Raspberry.";
  button.disabled = false;
}
async function startDashboardUpdate({ button, result, logEl }) {
  if (updatePolling) return;
  updatePolling = true;
  button.disabled = true;
  const startedAt = Date.now();
  result.textContent = updatePhaseText(
    { phase: "starting", message: "Avvio lo scarico da GitHub." }, 0, false);
  const ticker = setInterval(() => {
    result.textContent = updatePhaseText(
      { phase: "starting", message: "Avvio lo scarico da GitHub." },
      Math.floor((Date.now() - startedAt) / 1000), false);
  }, 1000);
  try {
    const data = await (await fetch("/api/update/run",
      { method: "POST" })).json();
    clearInterval(ticker);
    if (data.status) renderUpdateLog(logEl, data.status.log_tail);
    if (!data.ok) throw new Error(data.message || "Aggiornamento non avviato.");
    await pollDashboardUpdate({ button, result, logEl });
  } catch (err) {
    clearInterval(ticker);
    result.textContent = "\u2717 " + err.message
      + "\nIl pulsante \u00e8 di nuovo attivo: puoi riprovare, oppure "
      + "uscire al desktop e toccare \u00abAggiorna Dashboard Home\u00bb.";
    button.disabled = false;
  } finally { updatePolling = false; }
}
async function showLastUpdateStatus(result, logEl, button) {
  try {
    const status = await fetchUpdateStatus();
    renderUpdateLog(logEl, status.log_tail);
    if (!status || status.phase === "idle") return status;
    if (status.running) {
      if (!updatePolling && button) {
        updatePolling = true;
        button.disabled = true;
        pollDashboardUpdate({ button, result, logEl })
          .finally(() => { updatePolling = false; });
      }
      return status;
    }
    const mark = status.phase === "success" ? "\u2713 " : "\u2717 ";
    const when = status.elapsed_seconds != null
      ? " (durata " + secondsText(status.elapsed_seconds) + ")" : "";
    result.textContent = mark + status.message + when;
    return status;
  } catch { return null; }
}

function buildPages(modules, webcams) {
  const trackEl = $("#track");
  // Webcam: una sola pagina, tasti interni per cambiare scatto.
  const holder = $("#webcam-pages");
  trackEl.querySelectorAll(".webcam-page").forEach(el => el.remove());
  holder.innerHTML = "";
  const cams = modules.webcam ? (webcams || []) : [];
  webcamCount = cams.length;
  if (cams.length) {
    webcamIndex = Math.min(webcamIndex, cams.length - 1);
    const sec = document.createElement("section");
    sec.className = "page webcam-page"; sec.dataset.view = "webcam";
    const render = () => {
      const cam = cams[webcamIndex];
      const bust = Math.floor(Date.now() / 120000);
      sec.setAttribute("aria-label", "Webcam " + cam.name);
      sec.innerHTML =
        `<img class="webcam-img" alt="Webcam ${esc(cam.name)}" ` +
        `src="${esc(cam.image_url)}?t=${bust}">` +
        `<div class="webcam-error" hidden>Scatto non disponibile ora: ` +
        `la webcam non risponde. Riprovo da solo tra pochi minuti.</div>` +
        `<div class="webcam-bar">` +
        `<div class="webcam-meta"><strong>${esc(cam.name)}</strong>` +
        `<span>${webcamPaused ? "carrellata in pausa · " : ""}scatto delle ` +
        `${timeFmt.format(new Date())} · fonte Valtline Webcam</span></div>` +
        `<div class="webcam-switch">` +
        cams.map((c, i) => `<button type="button" data-cam="${i}" class="${i === webcamIndex ? "active" : ""}">${esc(c.short || c.name)}</button>`).join("") +
        `</div></div>`;
      const img = sec.querySelector(".webcam-img");
      img.addEventListener("error", () => {
        img.hidden = true;
        sec.querySelector(".webcam-error").hidden = false;
      });
      img.addEventListener("click", () => {
        webcamPaused = true;
        clearTimeout(webcamTimer);
        render();
      });
      sec.querySelectorAll("[data-cam]").forEach(btn =>
        btn.addEventListener("click", () => {
          webcamIndex = Number(btn.dataset.cam);
          webcamPaused = false;
          render();
          scheduleWebcamCarousel();
        }));
    };
    webcamRender = render;
    render();
    holder.appendChild(sec);
  } else {
    webcamRender = null;
  }
  const order = ["home","lago_aria","fine_settimana","webcam","cielo","stelle","calendario","attivita","config"];
  const pages = [];
  for (const view of order) {
    if (view === "webcam") { pages.push(...holder.children); continue; }
    const el = trackEl.querySelector(`.page[data-view="${view}"]`);
    if (!el) continue;
    const visible = view === "home" || view === "config" || modules[view] !== false;
    el.style.display = visible ? "" : "none";
    if (visible) pages.push(el);
  }
  // Riordina fisicamente le pagine visibili nel track.
  for (const el of pages) trackEl.appendChild(el);
  trackEl.style.width = (pages.length * 100) + "vw";
  HASHES = pages.map(el => "#" + el.dataset.view.replace("_","-"));
  const nav = $("#nav"); nav.innerHTML = "";
  navButtons = pages.map((el, i) => {
    const btn = document.createElement("button");
    btn.type = "button"; btn.dataset.page = i;
    btn.textContent = VIEW_LABELS[el.dataset.view] || el.dataset.view;
    btn.addEventListener("click", () => goTo(i));
    nav.appendChild(btn); return btn;
  });
  const maint = document.createElement("button");
  maint.type = "button"; maint.id = "maintenance-open";
  maint.setAttribute("aria-label", "Manutenzione, esci dalla dashboard");
  maint.textContent = "•••";
  nav.appendChild(maint);
$("#maintenance-open").addEventListener("click", async () => {
  $("#maintenance").hidden = false;
  try {
    const res = await fetch("/api/settings", { cache: "no-store" });
    if (!res.ok) throw new Error("versione non leggibile");
    const d = await res.json();
    $("#maintenance-version").textContent = d.version
      ? "Versione in esecuzione: commit " + d.version
      : "Versione in esecuzione: non leggibile";
  } catch { $("#maintenance-version").textContent = "Versione in esecuzione: non leggibile"; }
  // Ultimo esito e registro sempre visibili dal touch; se un
  // aggiornamento e' in corso, riprendo a seguirne le fasi.
  if (!updatePolling) {
    showLastUpdateStatus($("#maintenance-result"),
      $("#maintenance-update-log"), $("#maintenance-update"));
  }
});
if (!$("#maintenance-check").dataset.bound) {
$("#maintenance-check").dataset.bound = "1";
$("#maintenance-check").addEventListener("click", async () => {
  const btn = $("#maintenance-check"), res = $("#maintenance-result");
  btn.disabled = true; btn.textContent = "Verifico…"; res.textContent = "";
  $("#maintenance-update").hidden = true;
  try {
    const data = await (await fetch("/api/check/update", { method: "POST" })).json();
    res.textContent = (data.ok ? "✓ " : "✗ ") + data.message;
    if (data.available) $("#maintenance-update").hidden = false;
  } catch { res.textContent = "✗ Verifica non riuscita: dashboard non raggiungibile."; }
  btn.disabled = false; btn.textContent = "Verifica repository";
});
$("#maintenance-update").addEventListener("click", () => {
  startDashboardUpdate({ button: $("#maintenance-update"),
    result: $("#maintenance-result"), logEl: $("#maintenance-update-log") });
});
}

  const wanted = HASHES.indexOf(initialHash);
  if (wanted >= 0) page = wanted;
  page = Math.min(page, pages.length - 1);
  trackEl.style.transition = "none";
  goTo(page, { fromUser: false });
  requestAnimationFrame(() => { trackEl.style.transition = ""; });
}

let config = null;
let autoHomeTimer = null;
let lastCalendar = null;
/* Filtro calendario: "all" oppure l'ID di un solo calendario.
   La scelta resta salvata sul dispositivo (PC o Raspberry). */
let calendarFilter = "all";
try { calendarFilter = localStorage.getItem("dashboard-calendar-filter") || "all"; } catch {}

/* ---------------- Navigazione ---------------- */
function goTo(next, { fromUser = true } = {}) {
  if (fromUser) dismissDashboardErrorScreen();
  const target = Math.min(Math.max(0, HASHES.length - 1), Math.max(0, next));
  if (target !== page) webcamPaused = false;
  page = target;
  track.style.transform = `translateX(${-page * 100}vw)`;
  navButtons.forEach((btn, i) => btn.classList.toggle("active", i === page));
  document.body.classList.toggle("stars-active", HASHES[page] === "#stelle");
  history.replaceState(null, "", HASHES[page]);
  if (fromUser) { restartAutoHome(); scheduleAutoSlide(); }
  const sb = $("#scroll-buttons");
  if (sb) sb.hidden = HASHES[page] !== "#config";
  scheduleWebcamCarousel();
}
/* Manutenzione dal touch: niente tastiera sul pannello. */
$("#maintenance-cancel").addEventListener("click", () => { $("#maintenance").hidden = true; });
$("#maintenance-exit").addEventListener("click", async () => {
  const btn = $("#maintenance-exit");
  btn.disabled = true; btn.textContent = "Esco…";
  try {
    const res = await fetch("/api/kiosk/exit", { method: "POST" });
    if (!res.ok) throw new Error("uscita non riuscita");
  } catch {
    btn.disabled = false; btn.textContent = "Esci al desktop";
    $("#maintenance-result").textContent =
      "✗ Uscita non riuscita: il programma sul Raspberry non " +
      "risponde. Riprova tra poco; se resta così, riavvia il Raspberry.";
  }
});
window.addEventListener("hashchange", () => {
  const idx = HASHES.indexOf(location.hash);
  if (idx >= 0 && idx !== page) goTo(idx);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "ArrowRight") goTo(page + 1);
  if (e.key === "ArrowLeft") goTo(page - 1);
  if (e.key === "Home") goTo(0);
});

/* Swipe touch: orizzontale deciso, senza rubare lo scroll verticale. */
let touchStart = null;
$("#viewport").addEventListener("pointerdown", (e) => {
  if (e.target.closest("button, input, a")) return;
  touchStart = { x: e.clientX, y: e.clientY };
});
$("#viewport").addEventListener("pointerup", (e) => {
  if (!touchStart) return;
  const dx = e.clientX - touchStart.x;
  const dy = e.clientY - touchStart.y;
  touchStart = null;
  if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.4) {
    goTo(page + (dx < 0 ? 1 : -1));
  } else {
    restartAutoHome();
  }
});

function restartAutoHome() {
  clearTimeout(autoHomeTimer);
  const seconds = config?.display?.auto_home_seconds ?? 120;
  if (seconds > 0 && page !== 0) {
    autoHomeTimer = setTimeout(() => goTo(0, { fromUser: false }), seconds * 1000);
  }
}

/* Scorrimento automatico pagine (Config → Aspetto): avanza in loop,
   pausa su tocco/navigazione manuale e con popup o Config aperti. */
let autoSlideTimer = null;
function autoSlideBlocked() {
  const configPage = HASHES.indexOf("#config");
  if (page === configPage) return true;
  for (const sel of ["#maintenance", "#leave-popup", "#sleep-overlay", "#place-editor", "#backup-confirm", "#dashboard-error"]) {
    const el = $(sel);
    if (el && !el.hidden) return true;
  }
  return false;
}
function scheduleAutoSlide() {
  clearTimeout(autoSlideTimer);
  if (!config?.display?.auto_slide_enabled && !pictureActive) return;
  const raw = Math.min(120, Math.max(5, config.display.auto_slide_seconds ?? 15));
  const base = pictureActive ? Math.max(20, raw) : raw;
  const seconds = HASHES[page] === "#webcam"
    ? base * Math.max(1, webcamCount) : base;
  autoSlideTimer = setTimeout(() => {
    if (!autoSlideBlocked()) {
      const total = HASHES.length;
      goTo((page + 1) % total, { fromUser: false });
    }
    scheduleAutoSlide();
  }, seconds * 1000);
}

/* ---------------- Orologio e notte ---------------- */
let timeFmt, dateFmt, dayFmt, shortDayFmt;
function setFormatters(timeZone) {
  const tz = timeZone ? { timeZone } : {};
  timeFmt = new Intl.DateTimeFormat("it-IT", { hour: "2-digit", minute: "2-digit", ...tz });
  dateFmt = new Intl.DateTimeFormat("it-IT", { weekday: "long", day: "numeric", month: "long", ...tz });
  dayFmt = new Intl.DateTimeFormat("it-IT", { weekday: "long", day: "numeric", month: "long", ...tz });
  shortDayFmt = new Intl.DateTimeFormat("it-IT", { weekday: "short", day: "numeric", ...tz });
}
setFormatters(null); // prima risposta del backend: fuso del dispositivo
const capitalize = (s) => s.charAt(0).toUpperCase() + s.slice(1);
let lastMinute = "";
function tickClock() {
  const now = new Date();
  const hhmm = timeFmt.format(now);
  if (hhmm !== lastMinute) {
    lastMinute = hhmm;
    $("#clock").textContent = hhmm;
    $("#date-line").textContent = capitalize(dateFmt.format(now));
    applyNightMode(now);
  }
}
function minutesOf(hhmm) {
  const [h, m] = String(hhmm || "0:0").split(":").map(Number);
  return h * 60 + m;
}
function applyNightMode(now = new Date()) {
  const theme = config?.display?.theme ?? "auto";
  const night = config?.display?.night_mode;
  let isNightWindow = false;
  if (night?.enabled) {
    const current = now.getHours() * 60 + now.getMinutes();
    const start = minutesOf(night.start), end = minutesOf(night.end);
    isNightWindow = start <= end ? current >= start && current < end
                                 : current >= start || current < end;
  }
  // Sfondo nero: sempre, oppure di notte in automatico.
  // L'attenuazione resta separata, secondo il suo orario.
  document.body.classList.toggle(
    "night", theme === "nero" || (theme === "auto" && isNightWindow));
  document.body.classList.toggle("dimmed", isNightWindow);
  document.documentElement.style.setProperty("--dim", night?.dim_opacity ?? 0.18);
}
setInterval(tickClock, 1000);
tickClock();

/* ---------------- Rendering ---------------- */
const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function eventWhen(event, { withDay = false } = {}) {
  if (event.all_day) {
    const day = withDay ? shortDayFmt.format(new Date(event.start + "T12:00:00")) + " · " : "";
    return day + "tutto il giorno";
  }
  const start = new Date(event.start);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const eventDay = new Date(start); eventDay.setHours(0, 0, 0, 0);
  const dayPart = withDay && eventDay > today ? shortDayFmt.format(start) + " · " : "";
  return dayPart + timeFmt.format(start);
}
function eventRow(event, opts = {}) {
  return `<li><span class="when">${esc(eventWhen(event, opts))}</span>` +
    `<span class="what">${esc(event.title)}</span>` +
    (opts.showCalendar && event.calendar
      ? `<span class="where">${esc(event.calendar)}</span>` : "") +
    (event.location ? `<span class="where">${esc(event.location)}</span>` : "") + `</li>`;
}

function renderWeather(weather) {
  if (!weather?.available) {
    $("#weather-temp").textContent = "—°";
    $("#weather-label").textContent = "Meteo non disponibile";
    $("#weather-detail").textContent = "Controllo di nuovo tra poco.";
    return;
  }
  $("#weather-temp").textContent = `${Math.round(weather.temperature)}°`;
  $("#weather-label").textContent = weather.label;
  const sunEl = $("#home-sun");
  if (sunEl) sunEl.textContent = `alba ${weather.sunrise || "—"} · tramonto ${weather.sunset || "—"}`;
  const parts = [];
  if (weather.today_min != null && weather.today_max != null)
    parts.push(`min ${Math.round(weather.today_min)}° · max ${Math.round(weather.today_max)}°`);
  if (weather.rain_probability_today != null) parts.push(`pioggia ${weather.rain_probability_today}%`);
  if (weather.humidity != null) parts.push(`umidità ${Math.round(weather.humidity)}%`);
  if (weather.wind_kmh != null) parts.push(`vento ${Math.round(weather.wind_kmh)} km/h`);
  if (weather.stale) parts.push(weather.fetched_at ? "dati salvati delle " + timeFmt.format(new Date(weather.fetched_at)) : "dati salvati");
  $("#weather-detail").textContent = parts.join("   ·   ");
  $("#weather-source").textContent = "Fonte: Open-Meteo" +
    (weather.fetched_at ? " · aggiornato alle " + timeFmt.format(new Date(weather.fetched_at)) : "") +
    (weather.stale ? " · ultimo dato salvato" : "");
}
function renderLakeAir(state) {
  const lake = state.lake, air = state.air;
  if (lake?.available) {
    $("#lake-level").textContent = `${Math.round(lake.level_cm)} cm`;
    const trend = lake.trend_24h_cm == null ? "" :
      ` · ${lake.trend_24h_cm > 0 ? "+" : ""}${lake.trend_24h_cm} cm in 24 ore`;
    $("#lake-detail").textContent = `Stazione ${lake.station}${trend}`;
    $("#lake-source").textContent = "Fonte: ARPA Lombardia, open data Regione Lombardia" +
      (lake.stale ? " · ultimo dato salvato" : "");
  } else {
    $("#lake-level").textContent = "—";
    $("#lake-detail").textContent = "Livello non disponibile ora. Riprovo da solo.";
    $("#lake-source").textContent = "Fonte: ARPA Lombardia";
  }
  if (air?.available) {
    $("#air-aqi").textContent = air.aqi ?? "—";
    $("#air-detail").textContent =
      `${air.aqi_label} · PM2.5 ${air.pm2_5 ?? "—"} · PM10 ${air.pm10 ?? "—"} · UV ${air.uv ?? "—"}`;
    const pollen = Object.entries(air.pollen || {}).filter(([,v]) => v > 0);
    $("#pollen-line").textContent = pollen.length
      ? "Pollini: " + pollen.map(([k,v]) => `${k} ${v}`).join(" · ")
      : "Pollini: bassi o fuori stagione.";
    $("#air-source").textContent = "Fonte: Open-Meteo, modelli CAMS Copernicus" +
      (air.stale ? " · ultimo dato salvato" : "");
  } else {
    $("#air-aqi").textContent = "—";
    $("#air-detail").textContent = "Aria non disponibile ora. Riprovo da solo.";
    $("#air-source").textContent = "Fonte: Open-Meteo, modelli CAMS Copernicus";
  }
}
function renderWeekend(weather) {
  const days = (weather?.days || []).slice(0, 7);
  const todayEl = $("#meteo-today"), daysEl = $("#meteo-days");
  if (!todayEl || !daysEl) return;
  const short = {"Parzialmente nuvoloso":"Nuvoloso", "Quasi sereno":"Sereno",
    "Nebbia con brina":"Nebbia", "Pioviggine leggera":"Pioviggine",
    "Pioviggine intensa":"Pioviggine", "Pioggia leggera":"Pioggia",
    "Pioggia intensa":"Pioggia", "Pioggia gelata":"Pioggia",
    "Neve leggera":"Neve", "Neve intensa":"Neve",
    "Rovesci leggeri":"Rovesci", "Rovesci intensi":"Rovesci",
    "Rovesci di neve":"Neve", "Rovesci di neve intensi":"Neve",
    "Temporale con grandine":"Temporale", "Meteo variabile":"Variabile"};
  const cond = (label) => short[label] || label || "—";
  const wdShort = ["dom","lun","mar","mer","gio","ven","sab"];
  const fmtDate = (iso) => {
    const d = new Date(iso + "T12:00:00");
    const dd = String(d.getDate()).padStart(2, "0");
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    return {text: `${wdShort[d.getDay()]} ${dd}/${mm}`, wd: d.getDay()};
  };
  if (!weather?.available || !days.length) {
    todayEl.innerHTML = `<p class="empty">Previsione non disponibile ora. Riprovo da solo.</p>`;
    daysEl.innerHTML = "";
  } else {
    const t = days[0];
    todayEl.innerHTML =
      `<h2>Oggi · ${fmtDate(t.date).text}</h2><div class="meteo-temp">${Math.round(weather.temperature)}°</div>` +
      `<div class="meteo-cond">${esc(cond(weather.label))}</div>` +
      `<div class="muted">min ${Math.round(t.min)}° · max ${Math.round(t.max)}°</div>` +
      `<div class="muted">pioggia ${t.rain_probability ?? "—"}%` +
      (weather.humidity != null ? ` · umidità ${Math.round(weather.humidity)}%` : "") + `</div>`;
    const head = `<div class="meteo-row meteo-head"><span>Data</span><span>Condizione</span>` +
      `<span class="meteo-minmax">Min–Max</span><span class="meteo-rain">Pioggia</span></div>`;
    daysEl.innerHTML = head + days.map((d, i) => {
      const f = fmtDate(d.date);
      const cls = "meteo-row" + ((f.wd === 6 || f.wd === 0) ? " weekend" : "") + (i === 0 ? " today" : "");
      return `<div class="${cls}"><span class="meteo-day">${f.text}</span>` +
        `<span class="meteo-label">${esc(cond(d.label))}</span>` +
        `<span class="meteo-minmax">${Math.round(d.min)}–${Math.round(d.max)}°</span>` +
        `<span class="meteo-rain">${d.rain_probability ?? "—"}%</span></div>`;
    }).join("");
  }
  $("#weekend-source").textContent = "Fonte: Open-Meteo · Como" +
    (weather?.fetched_at ? " · aggiornato alle " + timeFmt.format(new Date(weather.fetched_at)) : "") +
    (weather?.stale ? " · ultimo dato salvato" : "");
}

function calendarList(calendar) {
  if (calendar?.calendars?.length) return calendar.calendars;
  const seen = new Map();
  for (const e of calendar?.events ?? []) {
    const id = e.calendar_id || e.calendar;
    if (id && !seen.has(id)) seen.set(id, { id, name: e.calendar || id });
  }
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name, "it"));
}

function groupByDay(events) {
  const fmt = new Intl.DateTimeFormat("en-CA", { timeZone: config?.timezone });
  const groups = new Map();
  const sorted = [...events].sort((a, b) =>
    String(a.start).localeCompare(String(b.start)) || a.title.localeCompare(b.title, "it"));
  for (const e of sorted) {
    const key = e.all_day ? String(e.start).slice(0, 10) : fmt.format(new Date(e.start));
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(e);
  }
  return [...groups.entries()].sort().map(([date, evts]) => ({ date, events: evts }));
}


function renderHomeLakeAir(state) {
  const lake = state.lake, air = state.air;
  if (lake?.available) {
    $("#home-lake").textContent = `${Math.round(lake.level_cm)} cm`;
    const trend = lake.trend_24h_cm == null ? "" :
      ` · ${lake.trend_24h_cm > 0 ? "+" : ""}${lake.trend_24h_cm} cm in 24 ore`;
    $("#home-lake-detail").textContent =
      `Stazione ${lake.station}${trend} · Fonte: ARPA Lombardia` +
      (lake.stale ? " · ultimo dato salvato" : "");
  } else {
    $("#home-lake").textContent = "Non disponibile";
    $("#home-lake-detail").textContent =
      "La fonte ARPA Lombardia non risponde ora. Riprovo da solo.";
  }
  if (air?.available) {
    $("#home-air").textContent = `AQI ${air.aqi ?? "—"} · ${air.aqi_label}`;
    $("#home-air-detail").textContent =
      `PM2.5 ${air.pm2_5 ?? "—"} · PM10 ${air.pm10 ?? "—"} · Fonte: Open-Meteo CAMS` +
      (air.stale ? " · ultimo dato salvato" : "");
  } else {
    $("#home-air").textContent = "Non disponibile";
    $("#home-air-detail").textContent =
      "La fonte Open-Meteo non risponde ora. Riprovo da solo.";
  }
}


function renderSky(sky) {
  if (!sky) return;
  const m = sky.moon || {};
  // Disegno Luna in SVG: cerchio con terminatore secondo la fase.
  const f = m.fraction ?? 0;
  const rx = Math.abs(Math.cos(2 * Math.PI * f)) * 46;
  const litRight = f < 0.5;
  const sweep = (f < 0.25 || (f > 0.5 && f < 0.75)) ? 0 : 1;
  $("#moon-art").innerHTML =
    `<svg viewBox="0 0 100 100" class="moon-svg" role="img" aria-label="${esc(m.phase || "Luna")}">` +
    `<circle cx="50" cy="50" r="46" class="moon-dark"/>` +
    `<path class="moon-lit" d="M 50 4 A 46 46 0 0 ${litRight ? 1 : 0} 50 96 ` +
    `A ${rx.toFixed(1)} 46 0 0 ${sweep} 50 4 Z"/></svg>`;
  $("#moon-phase").textContent = `${m.phase || "—"} · ${m.illumination_percent ?? "—"}% illuminata`;
  $("#moon-detail").textContent =
    `sorge ${m.rise || "—"} · cala ${m.set || "—"}`;
  const planets = sky.planets || [];
  $("#sky-planets").innerHTML = planets.length
    ? planets.map(p => `<div><strong>${esc(p.name)}</strong> a ${esc(p.direction)}, ${esc(p.height)}</div>`).join("") +
      `<div class="small">alle ${esc(sky.planets_at || "")} circa</div>`
    : "Nessun pianeta ben visibile stasera dopo il tramonto.";
  const iss = sky.iss || {};
  $("#sky-iss").textContent = !iss.available
    ? (iss.message || "Passaggi non disponibili ora.")
    : iss.time
      ? `Prossimo passaggio visibile: ${iss.date} alle ${iss.time}, verso ${iss.direction}, altezza massima ${iss.max_altitude_deg}°` +
        (iss.stale ? " · ultimo dato salvato" : "")
      : (iss.message || "Nessun passaggio ben visibile nelle prossime notti.");
  const sh = sky.shower || {};
  $("#sky-shower").textContent = sh.name
    ? `${sh.name}: picco il ${sh.peak}` +
      (sh.days === 0 ? ", stanotte" : sh.days === 1 ? ", domani" : `, tra ${sh.days} giorni`)
    : "—";
}

/* Pagina Stelle: mappa circolare sempre scura. Le coordinate di
   disegno (riquadro 400x400) le calcola il backend: nord in alto,
   est a sinistra, ovest a destra. Qui si disegna soltanto. */
function renderStars(stars) {
  const mapEl = $("#stars-map");
  if (!mapEl) return;
  if (!stars?.available) {
    mapEl.innerHTML =
      `<svg viewBox="0 0 400 400" aria-hidden="true">` +
      `<circle cx="200" cy="200" r="186" class="stars-horizon"/>` +
      `<text x="200" y="196" class="stars-empty">Mappa non disponibile ora.</text>` +
      `<text x="200" y="220" class="stars-empty">Riprovo da solo tra pochi minuti.</text></svg>`;
    $("#stars-when").textContent = "Como";
    $("#stars-note").textContent =
      stars?.message || "Mappa delle stelle non disponibile ora. Riprovo da solo.";
    $("#stars-best").innerHTML = "";
    $("#stars-bodies").textContent = "";
    $("#stars-source").textContent = "";
    return;
  }
  const rings = [62, 124].map((r) =>
    `<circle cx="200" cy="200" r="${r}" class="stars-ring"/>`).join("");
  const lines = (stars.lines || []).map(([x1, y1, x2, y2]) =>
    `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" class="stars-line"/>`).join("");
  const dots = (stars.stars || []).map((s) =>
    `<circle cx="${s.x}" cy="${s.y}" r="${s.r}" class="stars-star" opacity="${s.opacity}"/>`).join("");
  const labels = (stars.labels || []).map((l) =>
    `<text x="${l.x}" y="${l.y}" class="stars-label">${esc(l.name)}</text>`).join("");
  const bodies = (stars.bodies || []).map((b) =>
    `<circle cx="${b.x}" cy="${b.y}" r="${b.kind === "luna" ? 7 : 4.5}" class="stars-body-${esc(b.kind)}"/>` +
    `<text x="${b.label_x}" y="${b.label_y}" class="stars-body-label">${esc(b.name)}</text>`).join("");
  const c = stars.cardinals || {};
  const cardinal = (pos, letter) => pos
    ? `<text x="${pos[0]}" y="${pos[1]}" class="stars-cardinal">${letter}</text>` : "";
  mapEl.innerHTML =
    `<svg viewBox="0 0 400 400" aria-hidden="true">` +
    `<circle cx="200" cy="200" r="186" class="stars-horizon"/>` +
    rings + lines + dots + bodies + labels +
    cardinal(c.nord, "N") + cardinal(c.sud, "S") +
    cardinal(c.est, "E") + cardinal(c.ovest, "O") + `</svg>`;
  $("#stars-when").textContent =
    `Como · ${stars.date_label} · ore ${stars.time_label}`;
  $("#stars-note").textContent = stars.light_note || "";
  const best = stars.best || [];
  $("#stars-best").innerHTML = best.length
    ? best.map((b) =>
        `<li><strong>${esc(b.name)}</strong> <span>· ${esc(b.where)}</span></li>`).join("")
    : `<li>Nessuna costellazione ben alta in questo momento.</li>`;
  const moon = stars.moon || {};
  const bodyNames = (stars.bodies || []).map((b) => b.name);
  const bodyParts = [];
  if (moon.phase) {
    bodyParts.push(moon.above_horizon
      ? `Luna ${String(moon.phase).toLowerCase()}, ${moon.illumination_percent}% illuminata, a ${moon.direction}.`
      : `Luna ${String(moon.phase).toLowerCase()}, ${moon.illumination_percent}% illuminata, sotto l'orizzonte.`);
  }
  const planetsUp = bodyNames.filter((n) => n !== "Luna");
  if (planetsUp.length) {
    bodyParts.push(`In mappa anche: ${planetsUp.join(", ")}.`);
  }
  $("#stars-bodies").textContent = bodyParts.join(" ");
  $("#stars-source").textContent = stars.source || "";
}

function renderCalendar(calendar) {
  lastCalendar = calendar;
  const calendars = calendarList(calendar);
  if (calendarFilter !== "all" && !calendars.some((c) => c.id === calendarFilter)) {
    calendarFilter = "all";
  }
  /* Selettore: Tutti + un pulsante per calendario (solo se ce n'è più d'uno). */
  $("#calendar-filter").innerHTML = calendars.length > 1
    ? [{ id: "all", name: "Tutti" }, ...calendars].map((c) =>
        `<button type="button" data-calendar="${esc(c.id)}"` +
        ` class="${c.id === calendarFilter ? "active" : ""}"` +
        ` aria-pressed="${c.id === calendarFilter}">${esc(c.name)}</button>`).join("")
    : "";

  const allEvents = calendar?.events ?? [];
  const events = calendarFilter === "all" ? allEvents
    : allEvents.filter((e) => (e.calendar_id || e.calendar) === calendarFilter);
  const showCalendar = calendarFilter === "all" && calendars.length > 1;

  const now = new Date();

  const todayKey = new Intl.DateTimeFormat("en-CA", { timeZone: config?.timezone }).format(now);
  const days = groupByDay(events);
  const today = days.find((d) => d.date === todayKey);
  $("#today-title").textContent = "Oggi · " + capitalize(dayFmt.format(now));
  $("#today-events").innerHTML = today?.events?.length
    ? today.events.map((e) => eventRow(e, { showCalendar })).join("")
    : `<li class="empty">Giornata libera.</li>`;

  const next = days.filter((d) => d.date > todayKey);
  $("#next-days").innerHTML = next.length
    ? next.map((d) => `<div class="day-group"><div class="day-name">${esc(capitalize(dayFmt.format(new Date(d.date + "T12:00:00"))))}</div>` +
        `<ul class="rows">${d.events.map((e) => eventRow(e, { showCalendar })).join("")}</ul></div>`).join("")
    : `<p class="empty">Niente in programma nei prossimi giorni.</p>`;

  $("#calendar-source").textContent =
    calendar?.source === "google" ? "Google Calendar" :
    calendar?.message ?? "";
}

$("#calendar-filter").addEventListener("click", (e) => {
  const button = e.target.closest("button[data-calendar]");
  if (!button) return;
  calendarFilter = button.dataset.calendar;
  try { localStorage.setItem("dashboard-calendar-filter", calendarFilter); } catch {}
  if (lastCalendar) renderCalendar(lastCalendar);
  restartAutoHome();
});

function renderTasks(tasks) {
  const open = tasks.filter((t) => !t.done);
  $("#tasks-count").textContent = open.length
    ? `${open.length} da fare` : "tutto fatto";
  $("#task-list").innerHTML = tasks.length
    ? tasks.map((t) => `<li class="${t.done ? "done" : ""}" data-id="${esc(t.id)}">
        <button type="button" class="task-check" data-action="toggle" aria-label="Segna come ${t.done ? "da fare" : "fatta"}">${t.done ? "✓" : ""}</button>
        <span class="task-title">${esc(t.title)}</span>
        <button type="button" class="task-del" data-action="delete" aria-label="Elimina attività">×</button>
      </li>`).join("")
    : `<li class="empty">Nessuna attività. Aggiungine una qui sopra.</li>`;
}

/* ---------------- Dati ---------------- */
function setDashboardRetryBusy(busy) {
  for (const sel of ["#dashboard-error-retry",
                     "#dashboard-error-banner-retry"]) {
    const btn = $(sel);
    if (!btn) continue;
    btn.disabled = busy;
    btn.textContent = busy ? "Riprovo…" : "Riprova ora";
  }
}
function scheduleDashboardRetry() {
  clearTimeout(dashboardRetryTimer);
  dashboardRetryTimer = setTimeout(
    () => { loadState(); }, DASHBOARD_RETRY_SECONDS * 1000);
}
function showDashboardError() {
  dashboardError = true;
  const screen = $("#dashboard-error");
  const banner = $("#dashboard-error-banner");
  if (!hasLoadedState && !dashboardErrorDismissed) {
    screen.hidden = false; banner.hidden = true;
  } else {
    // Dati precedenti (o Config aperta dall'utente): banner discreto,
    // le pagine sotto restano leggibili e toccabili.
    screen.hidden = true; banner.hidden = false;
  }
  document.body.classList.toggle(
    "dashboard-banner-visible", !banner.hidden);
  scheduleDashboardRetry();
}
function clearDashboardError() {
  dashboardError = false;
  dashboardErrorDismissed = false;
  clearTimeout(dashboardRetryTimer);
  $("#dashboard-error").hidden = true;
  $("#dashboard-error-banner").hidden = true;
  document.body.classList.remove("dashboard-banner-visible");
}
function dismissDashboardErrorScreen() {
  if (!dashboardError || hasLoadedState) return;
  dashboardErrorDismissed = true;
  $("#dashboard-error").hidden = true;
  $("#dashboard-error-banner").hidden = false;
  document.body.classList.add("dashboard-banner-visible");
}
$("#dashboard-error-retry").addEventListener("click", () => loadState());
$("#dashboard-error-banner-retry").addEventListener(
  "click", () => loadState());
$("#dashboard-error-config").addEventListener("click", () => {
  dismissDashboardErrorScreen();
  const idx = HASHES.indexOf("#config");
  if (idx >= 0) goTo(idx);
  // Config non deve restare bloccata da /api/state: le impostazioni
  // si ricaricano per conto loro.
  loadSettings();
});
$("#dashboard-error-maintenance").addEventListener("click", () => {
  const maint = $("#maintenance-open");
  if (maint) maint.click();
  else $("#maintenance").hidden = false;
});

async function dashboardHealthOk() {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 2500);
  try {
    const res = await fetch("/api/health",
      { cache: "no-store", signal: ctrl.signal });
    return res.ok;
  } catch { return false; }
  finally { clearTimeout(timer); }
}
function safeRender(fn) {
  // Una pagina rotta non deve accendere il banner generale.
  try { fn(); } catch { /* le altre pagine restano vive */ }
}
async function loadState() {
  if (loadStateInFlight) return false;
  loadStateInFlight = true;
  if (dashboardError) setDashboardRetryBusy(true);
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 20000);
  try {
    const response = await fetch("/api/state",
      { cache: "no-store", signal: ctrl.signal });
    if (!response.ok) throw new Error(response.status);
    const state = await response.json();
    config = state.config;
    // Backend ha risposto: banner via subito, prima dei disegni.
    hasLoadedState = true;
    clearDashboardError();
    safeRender(() => { setFormatters(config.timezone); lastMinute = ""; tickClock(); });
    safeRender(() => { $("#home-place").textContent = config.location_name + " · casa"; });
    safeRender(() => renderWeather(state.weather));
    safeRender(() => renderLakeAir(state));
    safeRender(() => renderHomeLakeAir(state));
    safeRender(() => renderWeekend(state.weather));
    safeRender(() => renderSky(state.sky));
    safeRender(() => renderStars(state.stars));
    safeRender(() => buildPages(config.modules || {}, state.webcams || []));
    safeRender(scheduleWebcamCarousel);
    safeRender(() => renderCalendar(state.calendar));
    safeRender(() => renderTasks(state.tasks));
    safeRender(applyNightMode);
    safeRender(restartAutoHome);
    safeRender(scheduleAutoSlide);
    safeRender(checkSleep);
    safeRender(checkPictureMode);
    return true;
  } catch {
    // Dati lenti/rotti ma programma vivo: niente banner falso.
    if (hasLoadedState && await dashboardHealthOk()) {
      clearDashboardError();
      scheduleDashboardRetry();
    } else {
      showDashboardError();
    }
    return false;
  } finally {
    clearTimeout(timer);
    loadStateInFlight = false;
    setDashboardRetryBusy(false);
  }
}
/* Navigazione e tre puntini esistono da subito, anche se la prima
   risposta non arriva mai: senza, in errore non si potrebbe ne'
   aprire Config ne' uscire al desktop. Le pagine vere (moduli e
   webcam da configurazione) arrivano col primo loadState riuscito. */
buildPages({}, []);
loadState();
setInterval(loadState, 5 * 60 * 1000); // il backend ha la sua cache meteo

/* ---------------- Attività: azioni ---------------- */
async function taskAction(url, options = {}) {
  await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
  loadState();
}
$("#task-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = $("#task-input");
  const title = input.value.trim();
  if (!title) return;
  input.value = "";
  taskAction("/api/tasks", { method: "POST", body: JSON.stringify({ title }) });
});
$("#task-list").addEventListener("click", (e) => {
  const button = e.target.closest("button[data-action]");
  if (!button) return;
  const id = button.closest("li").dataset.id;
  if (button.dataset.action === "toggle") taskAction(`/api/tasks/${id}/toggle`, { method: "POST" });
  if (button.dataset.action === "delete") taskAction(`/api/tasks/${id}`, { method: "DELETE" });
});
$("#clear-completed").addEventListener("click", () =>
  taskAction("/api/tasks/clear-completed", { method: "POST" }));

goTo(page, { fromUser: false });


/* Standby casa: dalle 23:30 schermo nero e retroilluminazione al minimo,
   tocco per riaccendere; se e' ancora fascia serale, dopo qualche
   minuto torna in standby da solo. */
let sleeping = false;
let wakeUntil = 0;

function inSleepWindow(now = new Date()) {
  const cfg = config?.display_sleep;
  if (!cfg?.enabled) return false;
  const current = minutesNow(now);
  const start = minutesOf(cfg.start ?? "23:30");
  const end = minutesOf(cfg.end ?? "07:00");
  return start <= end ? current >= start && current < end
                      : current >= start || current < end;
}

async function displayAction(action) {
  try {
    await fetch("/api/display", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }),
    });
  } catch { /* anteprima PC: resta la schermata nera software */ }
}

function enterSleep() {
  if (sleeping) return;
  sleeping = true;
  $("#sleep-clock").textContent = timeFmt.format(new Date());
  $("#sleep-overlay").hidden = false;
  displayAction("sleep");
}
function exitSleep() {
  if (!sleeping) return;
  sleeping = false;
  $("#sleep-overlay").hidden = true;
  displayAction("wake");
}
$("#sleep-overlay").addEventListener("pointerdown", () => {
  const cfg = config?.display_sleep ?? {};
  wakeUntil = Date.now() + (cfg.resleep_minutes ?? 5) * 60 * 1000;
  exitSleep();
});

function checkSleep(now = new Date()) {
  if (!config?.display_sleep?.enabled) return;
  if (inSleepWindow(now)) {
    if (!sleeping && Date.now() > wakeUntil) enterSleep();
    if (sleeping) $("#sleep-clock").textContent = timeFmt.format(now);
  } else if (sleeping) {
    exitSleep();
  }
}

setInterval(checkSleep, 20 * 1000);
/* Modalita quadro serale: pagine e webcam girano lente a luminosita
   bassa nell'orario impostato; a fine orario standby, tocco per
   riaccendere. Disabilitata finche' non la si attiva in Config. */
let pictureEndedFor = "";
async function setBrightness(percent) {
  try {
    await fetch("/api/display", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "set", percent }) });
  } catch { /* anteprima PC */ }
}
function inPictureWindow(now = new Date()) {
  const cfg = config?.display?.picture_mode;
  if (!cfg?.enabled) return false;
  const current = now.getHours() * 60 + now.getMinutes();
  const start = minutesOf(cfg.start ?? "20:00"), end = minutesOf(cfg.end ?? "23:30");
  return start <= end ? current >= start && current < end
                      : current >= start || current < end;
}
function checkPictureMode(now = new Date()) {
  const cfg = config?.display?.picture_mode;
  const active = inPictureWindow(now) && !sleeping;
  if (active && !pictureActive) {
    pictureActive = true;
    setBrightness(cfg.brightness_percent ?? 30);
    scheduleAutoSlide(); scheduleWebcamCarousel();
  } else if (!active && pictureActive) {
    pictureActive = false;
    setBrightness(config?.display?.brightness_percent ?? 100);
    scheduleAutoSlide();
    // Fine orario quadro: standby, risveglio a tocco.
    const stamp = now.toDateString();
    if (cfg?.enabled && pictureEndedFor !== stamp && !sleeping) {
      pictureEndedFor = stamp;
      wakeUntil = 0;
      enterSleep();
    }
  }
}
setInterval(checkPictureMode, 20 * 1000);


/* ---------------- Config (impostazioni dal touch) ---------------- */
const CONFIG_DEFS = [
  { group: "Aspetto" },
  { key: "display.theme", label: "Sfondo", type: "choice",
    options: [["auto", "Automatico"], ["eink", "E-ink"], ["nero", "Nero"]] },
  { key: "display.brightness_percent", label: "Luminosità generale (%)",
    type: "int", step: 10, min: 10, max: 100 },
  { key: "display.auto_slide_enabled", label: "Scorrimento automatico pagine", type: "bool" },
  { key: "display.auto_slide_seconds", label: "Tempo di transizione (secondi)",
    type: "int", step: 5, min: 5, max: 120 },
  { group: "Modalità quadro serale" },
  { key: "display.picture_mode.enabled", label: "Modalità quadro", type: "bool" },
  { key: "display.picture_mode.start", label: "Inizio modalità quadro", type: "time", step: 15 },
  { key: "display.picture_mode.end", label: "Fine modalità quadro (standby)", type: "time", step: 15 },
  { key: "display.picture_mode.brightness_percent", label: "Luminosità quadro (%)", type: "int", step: 10, min: 10, max: 80 },
  { group: "Pagine" },
  { key: "modules.lago_aria", label: "Pagina Lago e aria", type: "bool" },
  { key: "modules.fine_settimana", label: "Pagina Meteo", type: "bool" },
  { key: "modules.webcam", label: "Pagina Webcam", type: "bool" },
  { key: "modules.cielo", label: "Pagina Cielo di stasera", type: "bool" },
  { key: "modules.stelle", label: "Pagina Stelle", type: "bool" },
  { key: "modules.calendario", label: "Pagina Calendario", type: "bool" },
  { key: "modules.attivita", label: "Pagina Attività", type: "bool" },
  { group: "Webcam del lago" },
  { key: "webcams.como", label: "Como da Brunate", type: "bool" },
  { key: "webcams.sala-comacina", label: "Sala Comacina", type: "bool" },
  { key: "webcams.lenno", label: "Lenno", type: "bool" },
  { key: "webcams.tremezzo", label: "Tremezzo", type: "bool" },
  { key: "webcams.varenna", label: "Varenna", type: "bool" },
  { key: "webcams.bellano", label: "Bellano", type: "bool" },
  { key: "webcams.colico", label: "Colico", type: "bool" },
  { key: "webcams.domaso", label: "Domaso", type: "bool" },
  { group: "Standby serale" },
  { key: "display_sleep.enabled", label: "Standby serale", type: "bool" },
  { key: "display_sleep.start", label: "Inizio standby", type: "time", step: 15 },
  { key: "display_sleep.end", label: "Fine standby", type: "time", step: 15 },
  { key: "display_sleep.brightness_percent", label: "Luminosità in standby (%)", type: "int", step: 5, min: 0, max: 50 },
  { key: "display_sleep.resleep_minutes", label: "Torna in standby dopo (minuti)", type: "int", step: 1, min: 1, max: 30 },
  { group: "Attenuazione notturna" },
  { key: "display.night_mode.enabled", label: "Attenuazione notturna", type: "bool" },
  { key: "display.night_mode.start", label: "Inizio attenuazione", type: "time", step: 15 },
  { key: "display.night_mode.end", label: "Fine attenuazione", type: "time", step: 15 },
  { key: "display.night_mode.dim_percent", label: "Intensità attenuazione (%)", type: "int", step: 4, min: 0, max: 60 },
  { group: "Generale" },
  { key: "display.auto_home_seconds", label: "Ritorno alla home (secondi, 0 = mai)", type: "int", step: 30, min: 0, max: 600 },
  { key: "display.show_italian_holidays", label: "Festività italiane in calendario", type: "bool" },
];
let settings = null;
let settingsLoadFailed = false;

function shiftTime(value, deltaMinutes) {
  const [h, m] = String(value || "00:00").split(":").map(Number);
  const total = ((h * 60 + m + deltaMinutes) % 1440 + 1440) % 1440;
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

async function saveSetting(key, value) {
  $("#config-status").textContent = "Salvo…";
  try {
    const res = await fetch("/api/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ [key]: value }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Salvataggio non riuscito");
    settings = data.settings;
    $("#config-status").textContent = "Salvato ✓";
    renderConfig();
    loadState();
  } catch (err) {
    const msg = /fetch|network/i.test(err.message || "")
      ? "il programma sul Raspberry non risponde, riprova tra poco"
      : err.message;
    $("#config-status").textContent = `Errore: ${msg}`;
  }
}

/* Backup completo scaricabile (cambio micro SD): conferma touch prima,
   poi download vero del file (fetch POST + blob + a[download]). Una
   copia identica resta nella cartella personale sul Raspberry, col
   percorso dichiarato a schermo, perche' il kiosk puo' non mostrare
   dove salva il download. Il file puo' contenere chiavi e dati
   personali: mai su GitHub, mai in chat. */
function confirmBackup(title, text, yesLabel) {
  return new Promise((resolve) => {
    const box = $("#backup-confirm");
    $("#backup-confirm-title").textContent = title;
    $("#backup-confirm-text").textContent = text;
    const yes = $("#backup-confirm-yes"), no = $("#backup-confirm-no");
    yes.textContent = yesLabel;
    box.hidden = false;
    const done = (value) => {
      box.hidden = true;
      yes.onclick = null; no.onclick = null;
      resolve(value);
    };
    yes.onclick = () => done(true);
    no.onclick = () => done(false);
  });
}

function setBackupResult(text) {
  const el = $("#backup-full-result");
  if (el) el.textContent = text;
}

async function downloadFullBackup() {
  const ok = await confirmBackup(
    "Scaricare il backup completo?",
    "Il file contiene tutta la configurazione locale, coordinate e " +
    "luoghi, attivita' e le eventuali chiavi o credenziali Google " +
    "presenti sul Raspberry. Conservalo in un posto privato: mai su " +
    "GitHub o in un repository pubblico, mai in chat. Una copia " +
    "identica resta anche nella cartella personale sul Raspberry.",
    "Scarica backup completo");
  if (!ok) return;
  setBackupResult("Preparo il backup completo…");
  try {
    const res = await fetch("/api/backup/full/download", { method: "POST" });
    if (!res.ok) throw new Error("download non riuscito");
    const disposition = res.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="([^"]+)"/);
    const filename = match ? match[1]
      : "backup-completo-dashboard-home.json";
    const homeCopy = res.headers.get("X-Backup-Home-Copy");
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    setBackupResult(
      `✓ Download avviato: ${filename}. ` +
      (homeCopy
        ? `Copia identica sul Raspberry in ${decodeURIComponent(homeCopy)} ` +
          "(se il kiosk non mostra dove ha salvato il download, prendi " +
          "quella copia con una chiavetta USB). "
        : "") +
      "Conservalo privato: puo' contenere chiavi e dati personali, " +
      "mai su GitHub o in chat.");
  } catch {
    setBackupResult("✗ Download non riuscito: dashboard non raggiungibile. " +
      "Non e' stato scaricato niente.");
  }
}

async function restoreFullBackup(payloadText, sourceLabel) {
  const ok = await confirmBackup(
    "Ripristinare il backup completo?",
    `Fonte: ${sourceLabel}. Configurazione, impostazioni e attivita' ` +
    "locali correnti verranno sostituite da quelle del backup. Prima " +
    "di sovrascrivere, la dashboard salva una copia di sicurezza " +
    "dello stato corrente nella cartella data del progetto.",
    "Ripristina da backup");
  if (!ok) return;
  setBackupResult("Ripristino in corso…");
  try {
    const res = await fetch("/api/backup/full/restore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payloadText,
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.error || data.message || "ripristino non riuscito");
    }
    await loadSettings();
    loadState();
    setBackupResult("✓ " + data.message);
  } catch (err) {
    setBackupResult(`✗ ${err.message}`);
  }
}

async function restoreFullFromHome() {
  const ok = await confirmBackup(
    "Ripristinare la copia sul Raspberry?",
    "Viene usato il file backup-completo-dashboard-home piu' recente " +
    "nella cartella personale. Configurazione, impostazioni e " +
    "attivita' locali correnti verranno sostituite; prima viene " +
    "salvata una copia di sicurezza dello stato corrente.",
    "Ripristina copia sul Raspberry");
  if (!ok) return;
  setBackupResult("Ripristino in corso…");
  try {
    const res = await fetch("/api/backup/full/restore-home",
                            { method: "POST" });
    const data = await res.json();
    if (!data.ok) throw new Error(data.message || "ripristino non riuscito");
    await loadSettings();
    loadState();
    setBackupResult("✓ " + data.message);
  } catch (err) {
    setBackupResult(`✗ ${err.message}`);
  }
}

function renderConfig() {
  const list = $("#config-list");
  if (!settings) {
    if (settingsLoadFailed) {
      list.innerHTML =
        '<p class="empty">Config non raggiungibile ora: il programma ' +
        'sul Raspberry non risponde. Riprovo tra poco, oppure tocca ' +
        'Riprova ora.</p>' +
        '<button type="button" id="config-retry-settings" ' +
        'class="config-retry-btn">Riprova ora</button>';
      $("#config-retry-settings").addEventListener("click", () => {
        loadSettings(); loadState();
      });
    } else {
      list.innerHTML = '<p class="empty">Caricamento…</p>';
    }
    return;
  }
  list.innerHTML = "";
  const themeDef = CONFIG_DEFS.find((d) => d.key === "display.theme");
  if (themeDef) {
    const h = document.createElement("h2");
    h.className = "config-group"; h.textContent = "Aspetto";
    list.appendChild(h);
    const row = document.createElement("div"); row.className = "config-row";
    const label = document.createElement("span"); label.className = "config-label";
    label.textContent = themeDef.label; row.appendChild(label);
    const group = document.createElement("div");
    group.className = "config-choice";
    for (const [optionValue, optionLabel] of themeDef.options) {
      const btn = document.createElement("button"); btn.type = "button";
      btn.className = "toggle" + (settings[themeDef.key] === optionValue ? " on" : "");
      btn.textContent = optionLabel;
      btn.addEventListener("click", () => {
        if (settings[themeDef.key] !== optionValue) {
          saveSetting(themeDef.key, optionValue);
        }
      });
      group.appendChild(btn);
    }
    row.appendChild(group);
    list.appendChild(row);
    const brightDef = CONFIG_DEFS.find(
      (d) => d.key === "display.brightness_percent");
    if (brightDef) {
      const brow = document.createElement("div"); brow.className = "config-row";
      const blabel = document.createElement("span");
      blabel.className = "config-label"; blabel.textContent = brightDef.label;
      brow.appendChild(blabel);
      const bvalue = settings[brightDef.key] ?? 100;
      const minus = document.createElement("button"); minus.type = "button";
      minus.textContent = "−";
      minus.setAttribute("aria-label", "Diminuisci luminosità");
      const val = document.createElement("span"); val.className = "config-value";
      val.textContent = bvalue;
      const plus = document.createElement("button"); plus.type = "button";
      plus.textContent = "+";
      plus.setAttribute("aria-label", "Aumenta luminosità");
      const change = (dir) => {
        const next = Math.min(brightDef.max,
                              Math.max(brightDef.min, bvalue + dir * brightDef.step));
        if (next !== bvalue) saveSetting(brightDef.key, next);
      };
      minus.addEventListener("click", () => change(-1));
      plus.addEventListener("click", () => change(1));
      brow.append(minus, val, plus);
      list.appendChild(brow);
    }

    // Scorrimento automatico pagine, sotto Aspetto.
    const slideRow = document.createElement("div"); slideRow.className = "config-row";
    const slideLabel = document.createElement("span"); slideLabel.className = "config-label";
    slideLabel.textContent = "Scorrimento automatico pagine"; slideRow.appendChild(slideLabel);
    const slideBtn = document.createElement("button"); slideBtn.type = "button";
    const slideOn = !!settings["display.auto_slide_enabled"];
    slideBtn.className = "toggle" + (slideOn ? " on" : "");
    slideBtn.textContent = slideOn ? "Attivo" : "Spento";
    slideBtn.addEventListener("click", () =>
      saveSetting("display.auto_slide_enabled", !slideOn));
    slideRow.appendChild(slideBtn);
    list.appendChild(slideRow);
    const secsRow = document.createElement("div"); secsRow.className = "config-row";
    const secsLabel = document.createElement("span"); secsLabel.className = "config-label";
    secsLabel.textContent = "Tempo di transizione (secondi)"; secsRow.appendChild(secsLabel);
    const secsValue = settings["display.auto_slide_seconds"] ?? 15;
    const secsMinus = document.createElement("button"); secsMinus.type = "button";
    secsMinus.textContent = "−";
    secsMinus.setAttribute("aria-label", "Diminuisci tempo di transizione");
    const secsVal = document.createElement("span"); secsVal.className = "config-value";
    secsVal.textContent = secsValue;
    const secsPlus = document.createElement("button"); secsPlus.type = "button";
    secsPlus.textContent = "+";
    secsPlus.setAttribute("aria-label", "Aumenta tempo di transizione");
    const changeSecs = (dir) => {
      const next = Math.min(120, Math.max(5, secsValue + dir * 5));
      if (next !== secsValue) saveSetting("display.auto_slide_seconds", next);
    };
    secsMinus.addEventListener("click", () => changeSecs(-1));
    secsPlus.addEventListener("click", () => changeSecs(1));
    secsRow.append(secsMinus, secsVal, secsPlus);
    list.appendChild(secsRow);
  }

  const backupTitle = document.createElement("h2");
  backupTitle.className = "config-group"; backupTitle.textContent = "Backup e cambio micro SD";
  list.appendChild(backupTitle);

  // 1) Backup completo scaricabile: privato, per il cambio micro SD.
  const fullNote = document.createElement("div");
  fullNote.className = "config-check-result backup-warning";
  fullNote.textContent = "Backup completo (privato, per il cambio micro SD): un unico file scaricabile con configurazione locale completa, coordinate e luoghi, impostazioni di pagine/moduli/aspetto/modalità quadro/scorrimento/webcam, attività locali e le eventuali chiavi o credenziali Google presenti sul Raspberry. Può contenere chiavi e dati personali: conservalo in un posto privato, MAI su GitHub o in un repository pubblico, mai in chat. Una copia identica resta anche nella cartella personale sul Raspberry, col percorso dichiarato dopo il download.";
  list.appendChild(fullNote);
  const fullRow = document.createElement("div"); fullRow.className = "config-row backup-actions";
  const downloadBtn = document.createElement("button");
  downloadBtn.type = "button"; downloadBtn.className = "toggle on";
  downloadBtn.textContent = "Scarica backup completo";
  downloadBtn.addEventListener("click", downloadFullBackup);
  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.accept = ".json,application/json";
  fileInput.hidden = true;
  fileInput.setAttribute("aria-label", "Scegli il file di backup completo");
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files && fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    try {
      const text = await file.text();
      await restoreFullBackup(text, file.name);
    } catch {
      setBackupResult("✗ File non leggibile: non ho cambiato niente.");
    }
  });
  const restoreBtn = document.createElement("button");
  restoreBtn.type = "button"; restoreBtn.className = "toggle";
  restoreBtn.textContent = "Ripristina da backup";
  restoreBtn.addEventListener("click", () => fileInput.click());
  const restoreHomeBtn = document.createElement("button");
  restoreHomeBtn.type = "button"; restoreHomeBtn.className = "toggle";
  restoreHomeBtn.textContent = "Ripristina copia sul Raspberry";
  restoreHomeBtn.addEventListener("click", restoreFullFromHome);
  fullRow.append(downloadBtn, restoreBtn, restoreHomeBtn, fileInput);
  const fullResult = document.createElement("div");
  fullResult.className = "config-check-result"; fullResult.id = "backup-full-result";
  list.append(fullRow, fullResult);

  // 2) Backup senza segreti esistente: resta sul Pi, più condivisibile
  //    con cautela, ma chiavi e coordinate vanno reinserite.
  const backupNote = document.createElement("div");
  backupNote.className = "config-check-result";
  backupNote.textContent = "Backup senza segreti (solo impostazioni): resta solo su questo Raspberry, senza chiavi né coordinate precise, quindi è più condivisibile con cautela; la chiave, se presente, andrà reinserita al ripristino. Contiene comunque le tue impostazioni personali: non va mai messo su GitHub o repository pubblici.";
  list.appendChild(backupNote);
  const backupRow = document.createElement("div"); backupRow.className = "config-row";
  const backupLabel = document.createElement("span"); backupLabel.className = "config-label";
  backupLabel.textContent = "Configurazione senza segreti"; backupRow.appendChild(backupLabel);
  const backupResult = document.createElement("div"); backupResult.className = "config-check-result";
  backupResult.id = "backup-sanitized-result";
  for (const [label, path] of [["Salva configurazione", "/api/backup/save"], ["Ripristina", "/api/backup/restore"]]) {
    const b = document.createElement("button"); b.type = "button"; b.className = "toggle";
    b.textContent = label;
    b.addEventListener("click", async () => {
      b.disabled = true; backupResult.textContent = "Un momento…";
      try {
        const data = await (await fetch(path, { method: "POST" })).json();
        const message = (data.ok ? "✓ " : "✗ ") + data.message;
        if (data.ok && path.endsWith("restore")) {
          await loadSettings(); loadState();
          const fresh = $("#backup-sanitized-result");
          if (fresh) fresh.textContent = message;
        } else {
          backupResult.textContent = message;
        }
      } catch { backupResult.textContent = "✗ Operazione non riuscita: dashboard non raggiungibile."; }
      b.disabled = false;
    });
    backupRow.appendChild(b);
  }
  list.append(backupRow, backupResult);
  const checksTitle = document.createElement("h2");
  checksTitle.className = "config-group"; checksTitle.textContent = "Verifiche";
  list.appendChild(checksTitle);
  for (const check of [
    { path: "/api/check/weather", label: "Meteo (Open-Meteo)" },
    { path: "/api/check/air", label: "Aria e pollini (CAMS)" },
    { path: "/api/check/lake", label: "Livello del lago (ARPA)" },
    { path: "/api/check/webcam", label: "Webcam del lago (Valtline)" },
    { path: "/api/check/google", label: "Collegamento Google" },
    { path: "/api/check/update", label: "Aggiornamenti dashboard" },
  ]) {
    const row = document.createElement("div"); row.className = "config-row";
    const label = document.createElement("span"); label.className = "config-label";
    label.textContent = check.label; row.appendChild(label);
    const btn = document.createElement("button"); btn.type = "button";
    btn.className = "toggle"; btn.textContent = "Verifica";
    const result = document.createElement("div"); result.className = "config-check-result";
    const actionBtn = document.createElement("button");
    actionBtn.type = "button";
    actionBtn.className = "toggle on";
    actionBtn.textContent = "Aggiorna ora";
    actionBtn.hidden = true;
    const updateLog = document.createElement("div");
    updateLog.className = "update-log config-update-log";
    updateLog.hidden = true;
    updateLog.innerHTML = '<div class="update-log-title">'
      + 'Ultime righe del registro (data/update.log)</div><pre></pre>';
    actionBtn.addEventListener("click", () => {
      startDashboardUpdate({ button: actionBtn, result, logEl: updateLog });
    });
    btn.addEventListener("click", async () => {
      btn.textContent = "Verifico…"; result.textContent = "";
      actionBtn.hidden = true;
      try {
        const res = await fetch(check.path, { method: "POST" });
        const data = await res.json();
        result.textContent = (data.ok ? "✓ " : "✗ ") + data.message;
        if (check.path === "/api/check/update") {
          if (data.available) actionBtn.hidden = false;
          // Registro dell'ultimo aggiornamento anche in Config.
          try {
            const st = await fetchUpdateStatus();
            renderUpdateLog(updateLog, st.log_tail);
          } catch { /* il messaggio di verifica resta quello valido */ }
        }
      } catch {
        result.textContent = "✗ Verifica non riuscita: dashboard non raggiungibile.";
      }
      btn.textContent = "Verifica";
    });
    row.appendChild(btn);
    list.append(row, result, actionBtn, updateLog);
  }
  for (const def of CONFIG_DEFS) {
    if (def.key === "display.theme" || def.key === "display.brightness_percent" || def.key === "display.auto_slide_enabled" || def.key === "display.auto_slide_seconds" || def.group === "Aspetto") continue;
    if (def.group) {
      const h = document.createElement("h2");
      h.className = "config-group"; h.textContent = def.group;
      list.appendChild(h); continue;
    }
    const row = document.createElement("div"); row.className = "config-row";
    const label = document.createElement("span"); label.className = "config-label";
    label.textContent = def.label; row.appendChild(label);
    const value = settings[def.key];
    if (def.type === "choice") {
      const group = document.createElement("div");
      group.className = "config-choice";
      for (const [optionValue, optionLabel] of def.options) {
        const btn = document.createElement("button"); btn.type = "button";
        btn.className = "toggle" + (value === optionValue ? " on" : "");
        btn.textContent = optionLabel;
        btn.addEventListener("click", () => {
          if (value !== optionValue) saveSetting(def.key, optionValue);
        });
        group.appendChild(btn);
      }
      row.appendChild(group);
    } else if (def.type === "bool") {
      const btn = document.createElement("button"); btn.type = "button";
      btn.className = "toggle" + (value ? " on" : "");
      btn.textContent = value ? "Attivo" : "Spento";
      btn.addEventListener("click", () => saveSetting(def.key, !value));
      row.appendChild(btn);
    } else {
      const minus = document.createElement("button"); minus.type = "button";
      minus.textContent = "−"; minus.setAttribute("aria-label", `Diminuisci ${def.label}`);
      const val = document.createElement("span"); val.className = "config-value";
      val.textContent = value;
      const plus = document.createElement("button"); plus.type = "button";
      plus.textContent = "+"; plus.setAttribute("aria-label", `Aumenta ${def.label}`);
      const change = (dir) => {
        const next = def.type === "time"
          ? shiftTime(value, dir * def.step)
          : Math.min(def.max, Math.max(def.min, value + dir * def.step));
        if (next !== value) saveSetting(def.key, next);
      };
      minus.addEventListener("click", () => change(-1));
      plus.addEventListener("click", () => change(1));
      row.append(minus, val, plus);
    }
    list.appendChild(row);
  }
}

async function loadSettings() {
  try {
    const res = await fetch("/api/settings", { cache: "no-store" });
    if (!res.ok) throw new Error("impostazioni non disponibili");
    const data = await res.json();
    settings = data.settings;
    settingsLoadFailed = false;
    if (data.version) {
      $("#config-status").textContent = `Versione ${data.version}`;
    }
  } catch { settings = null; settingsLoadFailed = true; }
  renderConfig();
}
loadSettings();


/* Scorrimento trascinando il dito, implementato a mano: sul pannello
   touch Chromium puo' ricevere eventi "mouse" invece che touch, e in
   quel caso lo scorrimento nativo trascinando non parte. Qui il
   trascinamento verticale muove direttamente la lista. */
for (const selector of ["#next-days", "#today-events", "#task-list", "#config-list"]) {
  const el = $(selector);
  if (!el) continue;
  let drag = null;
  el.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button, input, a")) return;
    drag = { y: e.clientY, top: el.scrollTop, moved: false };
  });
  el.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dy = e.clientY - drag.y;
    if (Math.abs(dy) > 6) drag.moved = true;
    if (drag.moved) el.scrollTop = drag.top - dy;
  });
  for (const ev of ["pointerup", "pointercancel", "pointerleave"]) {
    el.addEventListener(ev, () => { drag = null; });
  }
}


/* Indicatore Online/Offline in alto a destra nella home, come la
   dashboard lavoro: pallino verde/rosso piu' scritta visibile.
   Controllo vero backend ogni 30 secondi, piu' reazione immediata
   agli eventi online/offline del browser. Attesa limitata: se il
   programma sul Raspberry non risponde, si legge Offline, non resta
   bloccato su Connessione... */
async function refreshNetStatus() {
  const el = $("#net-status");
  if (!el) return;
  const label = $("#net-label");
  const set = (online) => {
    el.className = online ? "online" : "offline";
    if (label) label.textContent = online ? "Online" : "Offline";
    el.title = online ? "Connessione internet attiva"
                      : "Connessione internet non attiva";
    el.setAttribute("aria-label", el.title);
  };
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 9000);
  try {
    const res = await fetch("/api/online",
      { cache: "no-store", signal: ctrl.signal });
    if (!res.ok) throw new Error(res.status);
    const data = await res.json();
    set(Boolean(data.online));
  } catch {
    set(false);
  } finally { clearTimeout(timer); }
}
refreshNetStatus();
setInterval(refreshNetStatus, 30000);
window.addEventListener("online", refreshNetStatus);
window.addEventListener("offline", refreshNetStatus);

/* Pulsanti ▲▼ nella pagina Config, come nella dashboard ufficio:
   tocco singolo = un passo; tenendo premuto scorre in continuo. */
function bindScrollButton(id, delta) {
  const btn = $(id);
  if (!btn) return;
  let timer = null;
  const step = () => $("#config-list")?.scrollBy({ top: delta, behavior: "smooth" });
  btn.addEventListener("pointerdown", (e) => {
    e.preventDefault(); step();
    timer = setInterval(step, 350);
  });
  for (const ev of ["pointerup", "pointerleave", "pointercancel"]) {
    btn.addEventListener(ev, () => clearInterval(timer));
  }
}
bindScrollButton("#scroll-up", -260);
bindScrollButton("#scroll-down", 260);
