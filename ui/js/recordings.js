import { API_MESSAGES, escapeHtml, fetchJson, formatDate } from "./api.js";
import { openPlayer } from "./player.js";

const RECORDINGS_URL = "/api/recordings";

/** Last `years` index from the API so year chips stay while a season loads. */
let lastYears = [];
let selectedYear = null;

function videoRow(sessionLabel, video) {
  const thumb =
    video.youtube_thumbnail_url ||
    (video.video_id ? `https://img.youtube.com/vi/${video.video_id}/hqdefault.jpg` : "");
  const published = formatDate(video.published_at);
  return `
    <div class="session-video" data-video-id="${escapeHtml(video.video_id || "")}">
      ${thumb ? `<img src="${escapeHtml(thumb)}" alt="">` : `<div style="width:88px;height:50px;background:var(--mist);border-radius:8px"></div>`}
      <div>
        <div style="font-weight:700">${escapeHtml(video.title || "Recording")}</div>
        ${published ? `<div class="muted" style="font-size:13px">${escapeHtml(published)}</div>` : ""}
      </div>
    </div>
  `;
}

function sessionDateRange(session) {
  const start = formatDate(session.starts_at);
  const end = formatDate(session.ends_at);
  if (start && end) {
    return start === end ? start : `${start} – ${end}`;
  }
  if (start) return `Starts ${start}`;
  if (end) return `Ends ${end}`;
  return "";
}

/** Newest publication first, matching the mobile Recordings tab. */
function videosNewestFirst(videos) {
  return videos
    .map((video, index) => ({ video, index }))
    .sort((a, b) => {
      const aAt = Date.parse(a.video.published_at || "");
      const bAt = Date.parse(b.video.published_at || "");
      const aMissing = Number.isNaN(aAt);
      const bMissing = Number.isNaN(bAt);
      if (aMissing && bMissing) return b.index - a.index;
      if (aMissing) return 1;
      if (bMissing) return -1;
      if (bAt !== aAt) return bAt - aAt;
      return b.index - a.index;
    })
    .map((entry) => entry.video);
}

function sessionTile(session) {
  const videos = videosNewestFirst(
    (session.videos || []).filter((v) => v && v.video_id)
  );
  const count = videos.length;
  const range = sessionDateRange(session);
  const meta = [
    range,
    count
      ? `${count} recording${count === 1 ? "" : "s"}`
      : "No recordings yet",
  ]
    .filter(Boolean)
    .join(" · ");
  const body = videos.length
    ? videos.map((video) => videoRow(session.label, video)).join("")
    : `<p class="muted" style="margin:0;padding:0 16px 14px">This session has no recordings yet.</p>`;
  return `
    <details class="session-tile">
      <summary>
        <h3>${escapeHtml(session.label || "Session")}</h3>
        <p class="muted" style="margin:4px 0 0">${escapeHtml(meta)}</p>
      </summary>
      ${body}
    </details>
  `;
}

function headingForYear(year) {
  const entry = lastYears.find((item) => Number(item.year) === Number(year));
  if (entry?.title) return entry.title;
  return year != null ? `${year} recordings` : "Recordings";
}

function yearTabsHtml(years, selected) {
  if (!years.length) return "";
  return `
    <div class="year-tabs" role="tablist" aria-label="Recording years">
      ${years
        .map(
          (entry) => `
        <button type="button" class="year-tab" role="tab"
          aria-selected="${Number(entry.year) === Number(selected)}"
          data-year="${escapeHtml(String(entry.year))}">${escapeHtml(String(entry.year))}</button>`
        )
        .join("")}
    </div>
  `;
}

function bindYearTabs(panel) {
  panel.querySelectorAll(".year-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const year = Number(btn.dataset.year);
      if (!Number.isFinite(year) || year === selectedYear) return;
      showRecordings({ year });
    });
  });
}

function bindVideoRows(panel) {
  panel.querySelectorAll(".session-video").forEach((row) => {
    row.addEventListener("click", () => {
      const videoId = row.dataset.videoId;
      if (!videoId) return;
      const title = row.querySelector("div > div")?.textContent || "Recording";
      openPlayer({ videoId, title, sectionTitle: "", startSeconds: 0 });
    });
  });
}

function renderPanel(panel, { years, year, headingHtml, bodyHtml }) {
  panel.innerHTML = `
    ${yearTabsHtml(years, year)}
    ${headingHtml || ""}
    ${bodyHtml || ""}
  `;
  bindYearTabs(panel);
  bindVideoRows(panel);
}

function statusHtml(text, spinner = false) {
  return `<div class="panel-status">${
    spinner ? `<div class="spinner"></div>` : ""
  }<p>${escapeHtml(text)}</p></div>`;
}

export async function showRecordings({ year } = {}) {
  const panel = document.getElementById("panel-recordings");
  if (year != null) selectedYear = year;

  const headingPlaceholder = `
    <h2 class="section-heading" style="margin-top:0">${escapeHtml(headingForYear(selectedYear))}</h2>
    <p class="section-sub">Open a session to browse its recordings. Tap a row to play here.</p>
  `;

  renderPanel(panel, {
    years: lastYears,
    year: selectedYear,
    headingHtml: headingPlaceholder,
    bodyHtml: statusHtml("Loading recordings…", true),
  });

  let waitPhase = "initial";
  try {
    const query =
      selectedYear != null ? `?year=${encodeURIComponent(selectedYear)}` : "";
    const { data } = await fetchJson(`${RECORDINGS_URL}${query}`, {}, {
      onSlow: () => {
        if (waitPhase === "retrying") return;
        waitPhase = "slow";
        renderPanel(panel, {
          years: lastYears,
          year: selectedYear,
          headingHtml: headingPlaceholder,
          bodyHtml: statusHtml(API_MESSAGES.takingLonger, true),
        });
      },
      onRetry: () => {
        waitPhase = "retrying";
        renderPanel(panel, {
          years: lastYears,
          year: selectedYear,
          headingHtml: headingPlaceholder,
          bodyHtml: statusHtml(API_MESSAGES.retrying, true),
        });
      },
    });

    const years = Array.isArray(data.years) ? data.years : lastYears;
    if (years.length) lastYears = years;
    selectedYear = Number(data.year) || selectedYear;

    const sessions = (data.sessions || []).slice().sort((a, b) => {
      const aKey = a.starts_at || a.ends_at || "";
      const bKey = b.starts_at || b.ends_at || "";
      return bKey.localeCompare(aKey);
    });
    const heading = data.title || `${data.year || ""} recordings`;
    const headingHtml = `
      <h2 class="section-heading" style="margin-top:0">${escapeHtml(heading)}</h2>
      <p class="section-sub">Open a session to browse its recordings. Tap a row to play here.</p>
    `;
    const bodyHtml = sessions.length
      ? sessions.map((session) => sessionTile(session)).join("")
      : statusHtml("No recordings are configured yet.");

    renderPanel(panel, {
      years: lastYears,
      year: selectedYear,
      headingHtml,
      bodyHtml,
    });
  } catch (err) {
    renderPanel(panel, {
      years: lastYears,
      year: selectedYear,
      headingHtml: headingPlaceholder,
      bodyHtml: `
      <div class="panel-status">
        <p>${escapeHtml(API_MESSAGES.requestFailed)}</p>
        <button type="button" class="btn secondary" id="recordingsRetry">Retry</button>
      </div>
    `,
    });
    document.getElementById("recordingsRetry")?.addEventListener("click", () => {
      showRecordings({ year: selectedYear ?? undefined });
    });
  }
}
