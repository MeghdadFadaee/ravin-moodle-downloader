import {
  $,
  all,
  esc,
  title,
  icon,
  button,
  cover,
  num,
  date,
  bytes,
  get,
  set,
  stored,
  normalized,
  link,
  guide,
  progress,
  courseURL,
  lessonURL,
  items,
  done,
  saved,
  key,
  exam,
  media,
  texts,
  kinds,
  controls,
  details,
  symbol,
  status,
  archives,
  primary,
  matches,
  panel,
  notice,
  copy,
  load,
} from "./library.js?v=0.20.0";

const home = document.body.dataset.page === "index";
const main = $("#main"),
  dialog = $("#panel");
const manifests = new Map();
let catalog,
  course,
  records,
  reader,
  sequence = 0;
const last = (c) => stored("ravin-last-" + c.id);
const search = (label) =>
  `<label class="search">${icon("search")}<input type="search" dir="auto" placeholder="${label}" aria-label="${label}"></label>`;
const palette = new Map();
function art(c, number = false) {
  return cover(palette.get(String(c.id)) || 0, number ? num(c.id) : "");
}
async function fetchCourse(c) {
  if (!manifests.has(c.id))
    manifests.set(
      c.id,
      load("courses/" + encodeURIComponent(c.id) + "/manifest.json")
        .then(({ course }) => {
          if (!Array.isArray(course?.sections)) throw Error("manifest");
          return course;
        })
        .catch((e) => {
          manifests.delete(c.id);
          throw e;
        }),
    );
  return manifests.get(c.id);
}
function header() {
  $("#header").innerHTML = `<div class="wrap bar">
    <a class="brand" href="index.html"><img src="assets/mark.svg" width="38" height="38" alt="">کتابخانهٔ راوین</a>
    ${home ? search("جست‌وجوی دوره، درس یا فایل…") : ""}
    <nav>${button("saved", "bookmark", "نشان‌شده‌ها", "<span>نشان‌شده‌ها</span>")}
    ${button("theme", document.documentElement.dataset.theme === "dark" ? "sun" : "moon", "تغییر پوسته")}
    ${button("info", "info", "اطلاعات کتابخانه")}</nav></div>`;
}
function info() {
  const s = catalog.stats || {};
  panel(
    "اطلاعات کتابخانه",
    `<p>${num(catalog.courses.length)} دوره · ${num(s.activities ?? s.records)} فعالیت</p>
    <p>${num(s.downloaded_files)} فایل دانلودشده از ${num(s.files)} فایل · ${bytes(s.downloaded_bytes)}</p>
    <p>آخرین به‌روزرسانی ‌${date(catalog.generated_at)}</p><p>پیشرفت مطالعه و نشان‌ها در همین مرورگر ذخیره می‌شوند.</p>`,
  );
}
function hit(c, i) {
  return `<a class="hit" href="${lessonURL(c, i)}">${icon(symbol(i))}<div>${title(i.title)}
    <small>${title(c.fullname)} · ${title(i.section)}</small></div>${icon("left")}</a>`;
}
async function findResults(target, bookmarks = false) {
  const token = ++sequence,
    q = normalized($("#header input")?.value);
  let count = 0,
    failed = 0;
  target.innerHTML = '<p role="status">در حال جست‌وجو…</p>';
  for (const entry of catalog.courses) {
    if (token !== sequence) return;
    try {
      const c = await fetchCourse(entry);
      if (token !== sequence) return;
      const results = c.sections.flatMap((s) =>
        s.items.filter((i) => (bookmarks ? saved(c, i) : matches(i, q) || normalized(s.name).includes(q))),
      );
      target.insertAdjacentHTML("beforeend", results.map((i) => hit(c, i)).join(""));
      count += results.length;
    } catch {
      failed++;
    }
  }
  if (token === sequence)
    target.firstElementChild.textContent = `${num(count)} ${bookmarks ? "نشان" : "درس پیدا شد"}${failed ? " · بارگذاری بعضی دوره‌ها ناموفق بود" : ""}`;
}
function card(c) {
  const total = c.record_count ?? c.activity_count ?? c.file_count ?? 0;
  let completed = Number(get("ravin-count-" + c.id, NaN));
  if (!Number.isFinite(completed)) {
    completed = 0;
    try {
      completed = Object.keys(localStorage).filter(
        (k) => k.startsWith("ravin-complete-" + c.id + "-") && get(k) === "1",
      ).length;
    } catch {}
  }
  return `<article class="card">
    <a class="cardTop" href="${courseURL(c)}">${art(c, true)}
      <div><small>${num(c.section_count)} فصل ‌ · ‌ ${num(total)} درس</small>
        <h2>${title(c.fullname)}</h2></div></a>
    ${progress(Math.min(completed, total || 0), total)}
    <div class="bar">${guide(c)}<a class="enter" href="${courseURL(c)}">ورود به دوره ${icon("left")}</a></div>
  </article>`;
}
function renderCards() {
  const q = normalized($("#header input").value);
  $("#resume").hidden = !!q;
  let courses = catalog.courses.filter((c) => normalized([c.fullname, c.shortname].join(" ")).includes(q));
  courses.sort(
    (a, b) =>
      ($("#sort").value === "recent" ? (last(b).time || 0) - (last(a).time || 0) : 0) ||
      a.fullname.localeCompare(b.fullname, "fa"),
  );
  $("#cards").innerHTML =
    courses.map(card).join("") ||
    `<p>${q ? "دوره‌ای پیدا نشد" : "هنوز دوره‌ای به کتابخانه اضافه نشده است."}</p>`;
}
function index() {
  const recent = catalog.courses
    .filter((c) => last(c).id != null)
    .sort((a, b) => last(b).time - last(a).time)[0];
  const r = recent && last(recent);
  main.innerHTML = `<div id="resume">${
    r
      ? `<a href="${lessonURL(recent, r, r.view)}" class="resume">
    ${art(recent)}<div><small>ادامهٔ مطالعه ‌ / ‌ ${title(recent.fullname)}</small><h2>${title(r.title)}</h2>
    ${esc(r.position)}</div>${icon("left")}</a>`
      : ""
  }</div>
    <div class="bar heading"><h1>دوره‌ها <sup>${num(catalog.courses.length)}</sup></h1>
    <div class="tools"><label>${icon("sort")}<select id="sort" aria-label="ترتیب دوره‌ها">
    <option value="name">نام دوره</option><option value="recent">آخرین مطالعه</option></select></label>
    ${button("grid", "grid", "نمای جلدها")}${button("list", "list", "نمای فهرست")}</div></div>
    <section id="cards"></section><section id="results"></section>`;
  $("#sort").value = get("ravin-sort", "name");
  $("#sort").onchange = (e) => {
    set("ravin-sort", e.target.value);
    renderCards();
  };
  layout(get("ravin-layout", "grid"));
  let debounce;
  $("#header input").oninput = () => {
    sequence++;
    clearTimeout(debounce);
    renderCards();
    $("#results").replaceChildren();
    if (normalized($("#header input").value)) debounce = setTimeout(() => findResults($("#results")), 220);
  };
  renderCards();
}
function layout(mode) {
  set("ravin-layout", mode);
  $("#cards").className = mode;
  for (const name of ["grid", "list"]) $(`[data-do="${name}"]`).setAttribute("aria-pressed", mode === name);
}

const filters = {
  all: "همهٔ منابع",
  video: "ویدئو",
  audio: "صوت",
  document: "اسناد",
  assessment: "آزمون‌ها",
  summary: "خلاصه",
  transcript: "متن درس",
  downloaded: "دانلودشده",
  missing: "فایل ناموجود",
  unread: "مطالعه‌نشده",
};
function includes(i, filter) {
  if (filter === "all") return true;
  if (filter === "unread") return !done(course, i);
  if (filter === "assessment") return exam(i);
  if (["summary", "transcript"].includes(filter)) return texts(i).includes(filter);
  return i.kind === filter || i.status === filter;
}
function row(i) {
  const resources = texts(i);
  const links = resources
    .map(
      (k) =>
        `<a href="${lessonURL(course, i, k)}">${kinds[k]}${i.state?.[k] === "stale" ? " (قدیمی)" : ""}</a>`,
    )
    .join("");
  return `<article class="lesson" data-id="${esc(i.id)}">
    <div class="lessonBody">${icon(symbol(i))}<div>
      <a class="lessonTitle" href="${lessonURL(course, i)}">${title(i.title)}</a>
      <div class="links">${media(i) ? `<a href="${lessonURL(course, i)}" data-play>پخش</a>` : ""}${links}${primary(i)}
      ${(!media(i) && !primary(i)) || exam(i) ? `<small>${status(i)}</small>` : ""}</div>
    </div></div>
    <div class="tools">${controls(course, i)}${button("details", "down", "جزئیات و نسخه‌ها", "", "aria-expanded=false")}</div>
    <div class="more" hidden></div></article>`;
}
function refreshProgress() {
  const n = records.filter((i) => done(course, i)).length;
  set("ravin-count-" + course.id, n);
  $("#studyProgress").innerHTML = progress(n, records.length);
  all(".chapter").forEach((el) => {
    const list = course.sections[el.dataset.index].items;
    $(".chapterCount", el).textContent =
      `${num(list.filter((i) => done(course, i)).length)} از ${num(list.length)}`;
  });
}
function renderRows() {
  const q = normalized($("#outline input[type=search]").value),
    f = $("#filter").value;
  let nav = "",
    content = "";
  course.sections.forEach((s, n) => {
    const entries = s.items.filter(
      (i) => (matches(i, q) || normalized(s.name).includes(q)) && includes(i, f),
    );
    if (!entries.length) return;
    nav += `<button data-section="${n}"><span>${num(n + 1)}</span>${title(s.name)}</button>`;
    content += `<details open class="chapter" id="chapter-${n}" data-index="${n}">
      <summary>${icon("down")}${title(s.name)}<small class="chapterCount"></small></summary>
      ${s.summary ? `<p dir="auto">${esc(s.summary)}</p>` : ""}${entries.map(row).join("")}</details>`;
  });
  $("#chapters").innerHTML = nav;
  $("#rows").innerHTML = content || "<p>درسی برای نمایش پیدا نشد.</p>";
  refreshProgress();
}
function outline() {
  const c = course;
  const stats = { transcripts: "متن درس", summaries: "خلاصه", assessments: "سؤالات آزمون" };
  main.innerHTML = `<section id="outline">
    <div class="bar crumbs"><a href="index.html">${icon("right")} دوره‌ها</a>${button("share", "share", "اشتراک‌گذاری دوره")}</div>
    <div class="courseHead">${art(c)}<div><small>${title(c.shortname)} ‌ · ‌ ${num(c.sections.length)} فصل</small>
      <h1>${title(c.fullname)}</h1><div id="studyProgress"></div></div>
      <div class="links">${guide(c)}${link(c.source_url, icon("link") + "سامانه", false)}</div></div>
    <details class="stats"><summary>اطلاعات منابع</summary>
      ${num(c.downloaded_count)} از ${num(c.file_count)} فایل دانلود شده · ${bytes(c.downloaded_bytes)}
      ${Object.entries(stats)
        .map(([k, label]) =>
          c.states?.[k] ? ` · ${label} ${num(c.states[k].complete)} از ${num(c.states[k].total)}` : "",
        )
        .join("")}
      ${c.summary_pdf ? ` · جزوه شامل ${num(c.summary_pdf.summary_count)} خلاصه` : ""}</details>
    <div class="columns"><aside><h3>فهرست فصل‌ها</h3><div id="chapters"></div></aside>
      <section><div class="filters">${button("chapters", "list", "فهرست فصل‌ها")}
       ${search("جست‌وجو در دوره")}<select id="filter" aria-label="فیلتر درس‌ها">${Object.entries(filters)
         .map(([k, v]) => `<option value="${k}">${v}</option>`)
         .join("")}</select></div>
      <div id="rows"></div></section></div></section><section id="reader" hidden></section>`;
  $("#outline input").oninput = renderRows;
  $("#filter").onchange = renderRows;
  renderRows();
}
function current(el) {
  const id = el.closest("[data-id]")?.dataset.id;
  return records?.find((i) => String(i.id) === id);
}
function sync(i) {
  all("[data-id]")
    .filter((el) => el.dataset.id === String(i.id))
    .forEach((el) => {
      $("input[type=checkbox]", el).checked = done(course, i);
      $('[data-do="mark"]', el).setAttribute("aria-pressed", saved(course, i));
    });
  refreshProgress();
}
document.addEventListener("change", (e) => {
  if (!e.target.matches(".complete input")) return;
  const i = current(e.target);
  set("ravin-complete-" + key(course, i), e.target.checked ? 1 : 0);
  sync(i);
  if ($("#filter").value === "unread") renderRows();
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const i = current(b),
    action = b.dataset.do;
  if (action === "theme") {
    const mode = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = mode;
    set("ravin-library-theme", mode);
    b.innerHTML = icon(mode === "dark" ? "sun" : "moon");
  }
  if (action === "info" && catalog) info();
  if (action === "saved" && catalog) {
    panel("نشان‌شده‌ها", '<div id="marks"></div>');
    findResults($("#marks"), true);
  }
  if (action === "close") dialog.close();
  if (action === "list" || action === "grid") layout(action);
  if (action === "share") {
    panel(
      "اشتراک‌گذاری",
      button("copy", "copy", "کپی پیوند", "کپی پیوند") +
        (navigator.share ? button("native", "share", "اشتراک‌گذاری", "اشتراک‌گذاری") : ""),
    );
  }
  if (action === "native") {
    dialog.close();
    try {
      await navigator.share({ url: location.href });
    } catch (err) {
      if (err.name !== "AbortError") await copy(location.href);
    }
  }
  if (action === "copy") {
    dialog.close();
    await copy(location.href);
  }
  if (action === "mark") {
    set("ravin-mark-" + key(course, i), saved(course, i) ? 0 : 1);
    sync(i);
  }
  if (action === "details") {
    const target = $(".more", b.closest("article"));
    target.hidden = !target.hidden;
    b.setAttribute("aria-expanded", !target.hidden);
    if (!target.hidden) target.innerHTML = details(i);
  }
  if (b.hasAttribute("data-archive")) {
    const version = archives(i)[b.dataset.archive];
    $("#mediaBox video,#mediaBox audio")?.pause();
    const tag = version.mimetype.startsWith("audio") ? "audio" : "video";
    panel("نسخهٔ آرشیوی", `<p>${title(version.filename)}</p><${tag} controls autoplay></${tag}>`);
    $(tag, dialog).src = version.url;
  }
  if (action === "chapters") panel("فصل‌ها", $("#chapters").innerHTML);
  if (b.dataset.section) {
    dialog.close();
    const chapter = $("#chapter-" + b.dataset.section);
    chapter.open = true;
    chapter.scrollIntoView();
    $("summary", chapter).focus({ preventScroll: true });
  }
});
dialog.addEventListener("close", () => {
  if (!dialog.open) dialog.replaceChildren();
});
dialog.onclick = (e) => {
  if (e.target.closest("a")) dialog.close();
};
let scroll = 0,
  priorFocus,
  playRequested = false;
main.addEventListener("click", (event) => {
  playRequested = !!event.target.closest("[data-play]") && !event.ctrlKey && !event.metaKey;
});
function route() {
  const params = new URLSearchParams(location.hash.slice(1));
  const i = records.find((item) => String(item.id) === params.get("item"));
  if (dialog.open) dialog.close();
  const resumePlayback = reader?.stop(i);
  if (!i) {
    if (params.has("item")) notice("این درس در فهرست دوره نیست");
    $("#reader").hidden = true;
    $("#outline").hidden = false;
    document.title = course.fullname + " | کتابخانهٔ راوین";
    window.scrollTo(0, scroll);
    priorFocus?.focus({ preventScroll: true });
    return;
  }
  if (!$("#outline").hidden) {
    scroll = scrollY;
    priorFocus = document.activeElement;
  }
  $("#outline").hidden = true;
  $("#reader").hidden = false;
  document.title = i.title + " | " + course.fullname;
  reader.start(course, i, params.get("view"), art(course), resumePlayback || playRequested);
  playRequested = false;
}
async function boot() {
  header();
  try {
    catalog = await load("courses/catalog.json");
    // Give the first six courses distinct plates, independent of display sorting.
    [...catalog.courses]
      .sort((a, b) => a.id - b.id)
      .forEach((c) => {
        let n = Number(c.id) % 24;
        while (
          palette.size < 24 &&
          [...palette.values()].some((p) => (palette.size < 6 ? p % 6 === n % 6 : p === n))
        )
          n = (n + 1) % 24;
        palette.set(String(c.id), n);
      });
    if (home) {
      index();
      return;
    }
    const id = new URLSearchParams(location.search).get("id");
    if (!/^\d+$/.test(id || "")) throw Error("invalid id");
    course = await fetchCourse({ id });
    records = items(course);
    outline();
    reader = await import("./reader.js?v=0.20.0");
    history.scrollRestoration = "manual";
    window.addEventListener("hashchange", route);
    route();
  } catch (error) {
    console.error(error);
    main.innerHTML =
      '<h1>بارگذاری انجام نشد</h1><p>نشانی و دسترسی به فایل‌های کتابخانه را بررسی کنید.</p><a href="index.html">بازگشت به کتابخانه</a> · <a href="">تلاش دوباره</a>';
  }
}
window.addEventListener("pageshow", (e) => {
  if (!e.persisted) return;
  if (home) index();
  else if (course) {
    for (const el of all("[data-id]")) {
      const i = current(el);
      $("input[type=checkbox]", el).checked = done(course, i);
      $('[data-do="mark"]', el).setAttribute("aria-pressed", saved(course, i));
    }
    refreshProgress();
  }
});
boot();
