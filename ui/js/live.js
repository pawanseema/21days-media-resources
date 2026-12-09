import {
  API_MESSAGES,
  countdownLabel,
  escapeHtml,
  fetchJson,
  formatDate,
  formatDateTime,
  formatTime,
} from "./api.js";
import { openPlayer } from "./player.js";

const SESSIONS_URL = "/api/live/sessions";
const RECENT_URL = "/api/live/recent";

/** Refresh relative countdown without refetching the API (Upcoming tab only). */
const COUNTDOWN_TICK_MS = 5 * 60 * 1000;
let countdownTimer = null;

function clearCountdownTimer() {
  if (countdownTimer != null) {
    clearInterval(countdownTimer);
    countdownTimer = null;
  }
}

export { clearCountdownTimer };

function startCountdownTimer(startsAt, isLive) {
  clearCountdownTimer();
  if (!startsAt || isLive) return;
  // shell.js clears this when navigating away from Upcoming.
  countdownTimer = setInterval(() => {
    const el = document.getElementById("liveCountdown");
    if (!el) {
      clearCountdownTimer();
      return;
    }
    el.textContent = countdownLabel(startsAt, false);
  }, COUNTDOWN_TICK_MS);
}

function openYouTube(item) {
  const videoId = (item.video_id || "").trim();
  if (!videoId) {
    if (item.youtube_live_url) window.open(item.youtube_live_url, "_blank", "noopener");
    return;
  }
  const startSeconds = Math.max(0, Number(item.playback_start_seconds) || 0);
  openPlayer({
    videoId,
    title: item.title || "Sahaja Yoga meditation",
    sectionTitle: item.channel_title || item.channel_handle || "",
    url: item.youtube_live_url || item.youtube_watch_url,
    startSeconds,
  });
}

function sessionCard(session) {
  const live = session.status === "live";
  const title = escapeHtml(session.title || "Sahaja Yoga meditation");
  const channel = session.channel_title || session.channel_handle || "";
  const start = session.starts_at;
  const dateLabel = formatDate(start);
  const timeLabel = formatTime(start);
  const countdown = countdownLabel(start, live);
  const hasYouTube = Boolean((session.video_id || "").trim() || session.youtube_live_url);
  const hasZoom = Boolean((session.zoom_meeting_url || "").trim());

  const actions = live
    ? `<div class="live-actions">
         <p class="muted live-actions-hint">Watch here, or join Zoom for the interactive meeting.</p>
         <div class="join-btn-row">
           <button type="button" class="join-btn" id="watchYoutube" ${hasYouTube ? "" : "disabled"}>
             <strong>Watch on YouTube</strong>
           </button>
           <button type="button" class="join-btn outline" id="joinZoom" ${hasZoom ? "" : "disabled"}>
             <strong>Join Zoom Meeting</strong>
           </button>
         </div>
       </div>`
    : "";

  return `
    <article class="surface-card">
      ${live
        ? `<span class="live-badge">LIVE</span>`
        : `<div class="upcoming-heading"><span class="upcoming-badge">Upcoming</span><span class="upcoming-aside">Online Meetings</span></div>`}
      <h2 style="margin:12px 0 8px">${title}</h2>
      ${channel ? `<div class="meta-line">${escapeHtml(channel)}</div>` : ""}
      ${dateLabel ? `<div class="meta-line">${escapeHtml(dateLabel)}</div>` : ""}
      ${timeLabel ? `<div class="meta-line">${escapeHtml(timeLabel)}</div>` : ""}
      <div class="meta-line" id="liveCountdown">${escapeHtml(countdown)}</div>
      ${actions}
    </article>
  `;
}

function emptyCard() {
  return `
    <article class="empty-card" style="text-align:center;padding:28px 20px">
      <h2 style="margin:0 0 8px">No live or upcoming session right now</h2>
      <p class="muted" style="margin:0">We look ahead 72 hours for the next stream.</p>
    </article>
  `;
}

function formatCenterTimeHour(timeHour) {
  const value = Number(timeHour);
  if (!Number.isFinite(value)) return "";
  const hour = Math.floor(value / 100);
  const minute = value % 100;
  if (hour < 0 || hour > 23 || minute < 0 || minute > 59) return "";
  const suffix = hour >= 12 ? "PM" : "AM";
  const hour12 = hour % 12 === 0 ? 12 : hour % 12;
  return `${hour12}:${String(minute).padStart(2, "0")} ${suffix}`;
}

function titleCaseDay(raw) {
  const text = String(raw || "").trim();
  if (!text) return "";
  const lower = text.toLowerCase();
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

function centerPlace(center) {
  return [center.district, center.state].filter((part) => String(part || "").trim()).join(", ");
}

function centerWhen(center) {
  const day = titleCaseDay(center.timeDay);
  const time = formatCenterTimeHour(center.timeHour);
  if (!day) return time;
  if (!time) return day;
  return `${day} · ${time}`;
}

function centerDistance(center) {
  const km = Number(center.distanceKm);
  if (!Number.isFinite(km)) return "";
  return `${km.toFixed(1)} km`;
}

/** Center detail HTML, keyed by id, so open/close does not call the API again. */
const centerDetailCache = new Map();
const centerDetailPending = new Map();

function centerRow(center) {
  const place = centerPlace(center);
  const when = centerWhen(center);
  const distance = centerDistance(center);
  return `
    <div class="nearby-center" data-center-id="${escapeHtml(center.id)}">
      <div class="nearby-center-head">
        <div>
          <div style="font-weight:700">${escapeHtml(center.name || "Meditation center")}</div>
          ${place ? `<div class="muted" style="font-size:13px">${escapeHtml(place)}</div>` : ""}
          ${when ? `<div class="muted" style="font-size:13px">${escapeHtml(when)}</div>` : ""}
          ${distance ? `<div class="muted" style="font-size:13px">${escapeHtml(distance)}</div>` : ""}
        </div>
        <button type="button" class="nearby-chevron" aria-expanded="false" aria-label="Show details"></button>
      </div>
      <div class="nearby-detail" hidden></div>
    </div>
  `;
}

function inPersonSection() {
  return `
    <details class="session-tile" id="inPersonTile" style="margin-top:18px">
      <summary>
        <span class="upcoming-heading">
          <span class="upcoming-badge">Upcoming</span>
          <span class="upcoming-aside">In-person Meetings near me</span>
        </span>
      </summary>
      <div id="inPersonBody"></div>
    </details>
  `;
}

function currentPosition() {
  return new Promise((resolve) => {
    if (!navigator.geolocation) {
      resolve(null);
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (position) => {
        const lat = position.coords && position.coords.latitude;
        const lng = position.coords && position.coords.longitude;
        if (lat == null || lng == null) resolve(null);
        else resolve({ lat, lng });
      },
      () => resolve(null),
      { enableHighAccuracy: false, timeout: 20000 }
    );
  });
}

function detailLine(text) {
  if (!text) return "";
  return `<div class="muted" style="font-size:13px">${escapeHtml(text)}</div>`;
}

async function loadNearbyCenters() {
  const body = document.getElementById("inPersonBody");
  if (!body) return;
  body.innerHTML = `<p class="muted" style="margin:0;padding:0 12px 12px">Finding centers near you…</p>`;
  const location = await currentPosition();
  if (!document.getElementById("inPersonBody")) return;
  if (!location) {
    body.innerHTML = `
      <p class="muted" style="margin:0;padding:0 12px 8px">Location is off. Allow location to find centers near you.</p>
      <p style="margin:0;padding:0 12px 12px"><button type="button" class="btn secondary" id="inPersonRetry">Retry</button></p>
    `;
    const retry = document.getElementById("inPersonRetry");
    if (retry) retry.addEventListener("click", loadNearbyCenters);
    return;
  }

  try {
    const { data } = await fetchJson(
      `/api/centers/nearby?lat=${encodeURIComponent(location.lat)}&lng=${encodeURIComponent(location.lng)}&radiusKm=50`
    );
    const results = Array.isArray(data.results) ? data.results : [];
    if (!results.length) {
      body.innerHTML = `<p class="muted" style="margin:0;padding:0 12px 12px">No centers within 50 km.</p>`;
      return;
    }
    body.innerHTML = results.map(centerRow).join("");
    body.querySelectorAll(".nearby-chevron").forEach((button) => {
      button.addEventListener("click", () => {
        const row = button.closest(".nearby-center");
        if (row) toggleCenterDetail(row, button);
      });
    });
  } catch (_) {
    body.innerHTML = `
      <p class="muted" style="margin:0;padding:0 12px 8px">Could not load nearby centers.</p>
      <p style="margin:0;padding:0 12px 12px"><button type="button" class="btn secondary" id="inPersonRetry">Retry</button></p>
    `;
    const retry = document.getElementById("inPersonRetry");
    if (retry) retry.addEventListener("click", loadNearbyCenters);
  }
}

function centerDetailHtml(data) {
  const detail = data.detail || {};
  const lat = data.lat;
  const lng = data.lng;
  const maps =
    lat != null && lng != null
      ? `<div style="margin-top:6px"><a href="https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(lat)},${encodeURIComponent(lng)}" target="_blank" rel="noopener noreferrer" style="font-weight:700;font-size:13px">Open in Maps</a></div>`
      : "";
  return `
    ${detailLine(detail.address || "")}
    ${detailLine(detail.contact_1_name || "")}
    ${detailLine(detail.contact_1_phone || "")}
    ${detailLine(detail.contact_1_email || "")}
    ${maps}
  `;
}

function loadCenterDetailHtml(id) {
  if (centerDetailCache.has(id)) return Promise.resolve(centerDetailCache.get(id));
  if (centerDetailPending.has(id)) return centerDetailPending.get(id);
  const pending = fetchJson(`/api/centers/${encodeURIComponent(id)}`)
    .then(({ data }) => {
      const html = centerDetailHtml(data);
      centerDetailCache.set(id, html);
      return html;
    })
    .finally(() => {
      centerDetailPending.delete(id);
    });
  centerDetailPending.set(id, pending);
  return pending;
}

async function toggleCenterDetail(row, button) {
  const host = row.querySelector(".nearby-detail");
  const open = button.getAttribute("aria-expanded") === "true";
  if (open) {
    host.hidden = true;
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-label", "Show details");
    return;
  }
  button.setAttribute("aria-expanded", "true");
  button.setAttribute("aria-label", "Hide details");
  host.hidden = false;
  const id = row.dataset.centerId;
  if (centerDetailCache.has(id)) {
    host.innerHTML = centerDetailCache.get(id);
    return;
  }
  if (!host.dataset.loaded) {
    host.innerHTML = `<div class="muted" style="font-size:13px">Loading…</div>`;
  }
  try {
    const html = await loadCenterDetailHtml(id);
    if (button.getAttribute("aria-expanded") !== "true") return;
    host.innerHTML = html;
    host.dataset.loaded = "1";
  } catch (_) {
    if (button.getAttribute("aria-expanded") !== "true") return;
    host.innerHTML = `<div class="muted" style="font-size:13px">Could not load the center details.</div>`;
  }
}

function recentCard(item) {
  const thumb =
    item.youtube_thumbnail_url ||
    (item.video_id ? `https://img.youtube.com/vi/${item.video_id}/hqdefault.jpg` : "");
  const when = formatDateTime(item.starts_at || item.published_at);
  const channel = item.channel_title || item.channel_handle || "";
  return `
    <div class="session-video" data-recent-id="${escapeHtml(item.video_id || "")}">
      ${thumb
        ? `<img src="${escapeHtml(thumb)}" alt="">`
        : `<div style="width:88px;height:50px;background:var(--mist);border-radius:8px;flex-shrink:0"></div>`}
      <div>
        <div style="font-weight:700">${escapeHtml(item.title || "Recent session")}</div>
        ${channel ? `<div class="muted" style="font-size:13px">${escapeHtml(channel)}</div>` : ""}
        ${when ? `<div class="muted" style="font-size:13px">${escapeHtml(when)}</div>` : ""}
      </div>
    </div>
  `;
}

export async function showLive() {
  const panel = document.getElementById("panel-live");
  clearCountdownTimer();
  const setLoading = (text) => {
    panel.innerHTML = `<div class="panel-status"><div class="spinner"></div><p>${escapeHtml(text)}</p></div>`;
  };
  setLoading("Loading live sessions…");

  let sessionData = { session: null };
  let recentData = { items: [] };
  let error = "";
  let waitPhase = "initial";

  const onSlow = () => {
    if (waitPhase === "retrying") return;
    waitPhase = "slow";
    setLoading(API_MESSAGES.takingLonger);
  };
  const onRetry = () => {
    waitPhase = "retrying";
    setLoading(API_MESSAGES.retrying);
  };

  try {
    const sessionRes = await fetchJson(SESSIONS_URL, {}, { onRetry, onSlow });
    sessionData = sessionRes.data;
  } catch (err) {
    error = API_MESSAGES.requestFailed;
  }

  waitPhase = "initial";
  try {
    const recentRes = await fetchJson(RECENT_URL, {}, { onRetry, onSlow });
    recentData = recentRes.data;
  } catch (err) {
    if (!error) error = API_MESSAGES.requestFailed;
  }

  const session = sessionData.session;
  const items = Array.isArray(recentData.items) ? recentData.items : [];

  panel.innerHTML = `
    ${error
      ? `<div class="error-banner">
           <p>${escapeHtml(error)}</p>
           <button type="button" class="btn secondary" id="liveRetry">Retry</button>
         </div>`
      : ""}
    ${session ? sessionCard(session) : emptyCard()}
    <h2 class="section-heading">Recent</h2>
    <p class="section-sub">Tap to watch</p>
    <div id="recentList" class="${items.length ? "recent-list" : ""}">
      ${items.length
        ? items.map(recentCard).join("")
        : `<p class="muted">No recent recordings in the last 72 hours.</p>`}
    </div>
    ${inPersonSection()}
  `;

  const retry = document.getElementById("liveRetry");
  if (retry) retry.addEventListener("click", showLive);

  const watch = document.getElementById("watchYoutube");
  if (watch && session) watch.addEventListener("click", () => openYouTube(session));

  const zoom = document.getElementById("joinZoom");
  if (zoom && session && session.zoom_meeting_url) {
    zoom.addEventListener("click", () => {
      window.open(session.zoom_meeting_url, "_blank", "noopener");
    });
  }

  panel.querySelectorAll("[data-recent-id]").forEach((card, index) => {
    card.addEventListener("click", () => openYouTube(items[index]));
  });

  const inPerson = document.getElementById("inPersonTile");
  if (inPerson) {
    inPerson.addEventListener("toggle", () => {
      if (inPerson.open && !inPerson.dataset.loaded) {
        inPerson.dataset.loaded = "1";
        loadNearbyCenters();
      }
    });
  }

  if (session) {
    startCountdownTimer(session.starts_at, session.status === "live");
  }
}
