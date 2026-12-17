import { icon, cover } from "./art.js?v=0.20.0";
export { icon, cover };
export const $ = (s, root = document) => root.querySelector(s);
export const all = (s, root = document) => [...root.querySelectorAll(s)];
export const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
export const title = (text) => `<bdi>${esc(text)}</bdi>`;
export const num = (n) => Number(n || 0).toLocaleString("fa-IR");
export const date = (t) => (t && !isNaN(Date.parse(t)) ? new Date(t).toLocaleDateString("fa-IR") : "");
export const normalized = (text) =>
  String(text ?? "")
    .toLowerCase()
    .replace(/ي|ى/g, "ی")
    .replace(/ك/g, "ک")
    .replace(/[۰-۹٠-٩]/g, (d) => d.charCodeAt(0) % 16)
    .replace(/[\s\u200c\u064b-\u065f]/g, "");
export function bytes(size) {
  if (!(size > 0)) return "—";
  const n = Math.min(4, Math.floor(Math.log(size) / Math.log(1024)));
  return `<bdi dir="ltr">${+(size / 1024 ** n).toFixed(1)} ${["B", "KB", "MB", "GB", "TB"][n]}</bdi>`;
}
const memory = new Map();
export function get(key, fallback = "") {
  try {
    return localStorage.getItem(key) ?? memory.get(key) ?? fallback;
  } catch {
    return memory.get(key) ?? fallback;
  }
}
export function set(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    memory.set(key, String(value));
    notice("تغییرات فقط تا بستن صفحه ذخیره می‌شوند");
  }
}
export function stored(key) {
  try {
    return JSON.parse(get(key)) || {};
  } catch {
    return {};
  }
}
export const button = (action, glyph, label, text = "", extra = "") =>
  `<button type="button" data-do="${action}" aria-label="${esc(label)}" title="${esc(label)}" ${extra}>${icon(glyph)}${text}</button>`;
export function safe(value, local = true) {
  if (typeof value !== "string" || !value) return "";
  try {
    const url = new URL(value, location.href);
    if (!/^https?:$/.test(url.protocol) || (local && url.origin !== location.origin)) return "";
    return esc(url.href);
  } catch {
    return "";
  }
}
export function link(url, label, local = true) {
  const href = safe(url, local);
  return href
    ? `<a class="action" href="${href}" target="_blank" rel="noopener noreferrer">${label}</a>`
    : "";
}
export const courseURL = (c) => "course.html?id=" + encodeURIComponent(c.id);
export const items = (c) => c.sections.flatMap((s) => s.items);
export const key = (c, i) => `${c.id}-${i.id}`;
export const done = (c, i) => get("ravin-complete-" + key(c, i)) === "1";
export const saved = (c, i) => get("ravin-mark-" + key(c, i)) === "1";
export const exam = (i) => i.kind === "assessment" || i.activity_type === "quiz" || i.kind === "quiz";
const exams = {
  upcoming: "به‌زودی",
  active: "در حال برگزاری",
  unavailable: "در دسترس نیست",
  ended: "پایان‌یافته",
};
export const locked = (i) => exam(i) && ["upcoming", "active", "unavailable"].includes(i.assessment_status);
export const kinds = { questions: "سؤالات", summary: "خلاصه", transcript: "متن درس" };
export const texts = (i) =>
  Object.keys(kinds).filter((k) => safe(i.artifacts?.[k]?.url) && !(locked(i) && k === "questions"));
export const media = (i) =>
  !locked(i) && i.status === "downloaded" && safe(i.local_url) && ["video", "audio"].includes(i.kind);
export const view = (i) => (media(i) ? "media" : texts(i)[0] || "files");
export const lessonURL = (c, i, v = view(i)) =>
  courseURL(c) + "#item=" + encodeURIComponent(i.id) + "&view=" + encodeURIComponent(v);
export const matches = (i, q) =>
  normalized(
    [i.title, i.section, i.filename, ...(i.file_versions || []).map((v) => v.filename)].join(" "),
  ).includes(q);
export const symbol = (i) => (exam(i) ? "exam" : i.status === "online" ? "link" : i.kind);
export const progress = (n, total) =>
  `<div class="progress"><progress max="${Number(total) || 1}" value="${n}" aria-label="پیشرفت مطالعه"></progress>${num(n)} از ${num(total)} مطالعه شده</div>`;
export const guide = (c) =>
  c.summary_pdf?.url
    ? link(
        c.summary_pdf.url,
        icon("book") + "جزوهٔ PDF" + (c.summary_pdf.state === "stale" ? " <em>قدیمی</em>" : ""),
      )
    : "";
export function status(i) {
  if (exam(i) && exams[i.assessment_status]) return exams[i.assessment_status];
  return (
    {
      partial: "دانلود ناقص",
      error: "خطای دانلود",
      missing: "فایل موجود نیست",
      online: "آنلاین",
      downloaded: "دانلودشده",
    }[i.status] || "در دسترس نیست"
  );
}
export function primary(i) {
  if (locked(i)) return "";
  if (i.status === "downloaded" && !media(i))
    return link(i.local_url, icon("file") + (exam(i) ? "پیوست" : "باز کردن"));
  if (i.status === "online") return link(i.source_url, icon("link") + "سامانه", false);
  return "";
}
export function controls(c, i, label = false) {
  return (
    button("mark", "bookmark", "نشان کردن", "", `aria-pressed="${saved(c, i)}"`) +
    `<label class="complete" title="مطالعه شد"><input type="checkbox" aria-label="مطالعه شد" ${done(c, i) ? "checked" : ""}>${label ? "مطالعه شد" : ""}</label>`
  );
}
const states = { complete: "آماده", missing: "ناموجود", stale: "قدیمی", partial: "ناقص", error: "خطا" };
export const archives = (i) => (i.file_versions || []).filter((v) => v.state === "archived" && safe(v.url));
export function details(i) {
  const versions = archives(i);
  const history = versions
    .map(
      (v, n) => `<li>${title(v.filename)} · ${bytes(v.size)} · ${date(v.modified_at)}
    ${/^(video|audio)\//.test(v.mimetype) ? `<button data-archive="${n}">پخش نسخهٔ آرشیوی</button>` : link(v.url, "باز کردن نسخهٔ آرشیوی")}</li>`,
    )
    .join("");
  return `<div class="details">${i.description ? `<p dir="auto">${esc(i.description)}</p>` : ""}
    ${i.filename ? `<div>${(i.file_versions || []).some((v) => v.state === "current") ? "نسخهٔ فعلی · " : ""}${title(i.filename)} · ${bytes(i.local_bytes || i.size)}</div>` : ""}
    ${status(i)} ${i.lms_completed ? " · تکمیل‌شده در سامانه" : ""}
    ${Object.entries(i.state || {})
      .filter(([k, v]) => Object.hasOwn(kinds, k) && Object.hasOwn(states, v) && !locked(i))
      .map(([k, v]) => " · " + kinds[k] + " " + states[v])
      .join("")}
    ${history && !locked(i) ? `<h4>نسخه‌های آرشیوی</h4><ul>${history}</ul>` : ""}</div>`;
}
let timer;
export function notice(message) {
  $("#toast").textContent = message;
  clearTimeout(timer);
  timer = setTimeout(() => ($("#toast").textContent = ""), 3000);
}
export function panel(heading, content) {
  const dialog = $("#panel");
  dialog.innerHTML = `<div class="bar"><h2 id="panelTitle">${esc(heading)}</h2>${button("close", "close", "بستن")}</div>${content}`;
  dialog.showModal();
}
export async function copy(value) {
  try {
    await navigator.clipboard.writeText(value);
    notice("کپی شد");
  } catch {
    panel("کپی دستی", `<textarea readonly dir="ltr">${esc(value)}</textarea>`);
    $("#panel textarea").select();
  }
}
export async function load(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw Error(response.status);
  return response.json();
}
