import { escapeHtml, fetchJson } from "./api.js";

const NOTICES_URL = "/api/notices";
const STORAGE_KEY = "21days.dismissedNoticeIds";

let lastNotices = [];

function loadDismissed() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
    return Array.isArray(parsed) ? parsed.map(String) : [];
  } catch {
    return [];
  }
}

function saveDismissed(ids) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(ids));
  } catch {
    /* private mode / quota */
  }
}

function pruneDismissed(dismissed, currentIds) {
  const current = new Set(currentIds);
  return dismissed.filter((id) => current.has(id));
}

function currentIds() {
  return lastNotices.map((n) => String(n.id || "")).filter(Boolean);
}

function hideNotice(root) {
  root.hidden = true;
  root.innerHTML = "";
}

function dismissNotice(root, noticeId) {
  const kept = pruneDismissed(
    [...loadDismissed(), String(noticeId)],
    currentIds()
  );
  saveDismissed(kept);
  showFirstUndismissed(root);
}

function noticeText(notice) {
  const title = (notice.title || "").trim();
  const body = (notice.body || "").trim();
  if (title && body) return `${title} - ${body}`;
  return title || body;
}

function renderNotice(root, notice) {
  root.innerHTML = `
    <p>${escapeHtml(noticeText(notice))}</p>
    <button type="button" class="btn secondary" id="siteNoticeDismiss">Dismiss</button>
  `;
  root.hidden = false;

  document.getElementById("siteNoticeDismiss")?.addEventListener("click", () => {
    dismissNotice(root, notice.id);
  });
}

function showFirstUndismissed(root) {
  const dismissed = loadDismissed();
  const next = lastNotices.find(
    (n) => n && n.id && !dismissed.includes(String(n.id))
  );
  if (!next) {
    hideNotice(root);
    return;
  }
  renderNotice(root, next);
}

export async function initNotices() {
  const root = document.getElementById("siteNotice");
  if (!root) return;
  try {
    const { data } = await fetchJson(NOTICES_URL, {}, { retries: 1 });
    lastNotices = Array.isArray(data.notices) ? data.notices : [];
    saveDismissed(pruneDismissed(loadDismissed(), currentIds()));
    showFirstUndismissed(root);
  } catch {
    hideNotice(root);
  }
}
