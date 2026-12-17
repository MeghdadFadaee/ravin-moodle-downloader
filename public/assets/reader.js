import "./vendor/markdown-it.min.js";
import {
  $,
  all,
  esc,
  icon,
  button,
  title,
  num,
  courseURL,
  lessonURL,
  items,
  controls,
  media,
  texts,
  kinds,
  primary,
  details,
  copy,
  key,
  get,
  set,
  panel,
  safe,
} from "./library.js?v=0.20.0";

const md = window.markdownit({ html: false }).disable("image");
md.renderer.rules.link_open = (tokens, index, options, env, self) => {
  const t = tokens[index];
  if (!safe(t.attrGet("href"), false)) t.attrSet("href", "#");
  t.attrSet("target", "_blank");
  t.attrSet("rel", "noopener noreferrer");
  return self.renderToken(tokens, index, options);
};
const prefs = [
  ["size", "اندازهٔ قلم", 16, 26, 19],
  ["leading", "فاصلهٔ خطوط", 16, 26, 20],
  ["width", "عرض متن", 480, 980, 720],
];
const root = () => $("#reader");
let session;
function style() {
  for (const [name, , , , fallback] of prefs) {
    const value = Number(get("ravin-" + name, fallback));
    root().style.setProperty("--" + name, name === "leading" ? value / 10 : value + "px");
  }
}
function settings() {
  panel(
    "تنظیمات مطالعه",
    prefs
      .map(
        ([name, label, min, max, fallback]) =>
          `<label class="setting">${label}<input type="range" dir="ltr" data-pref="${name}" min="${min}" max="${max}" value="${Number(get("ravin-" + name, fallback))}"></label>`,
      )
      .join(""),
  );
  all("[data-pref]").forEach(
    (input) =>
      (input.oninput = () => {
        set("ravin-" + input.dataset.pref, input.value);
        style();
      }),
  );
}
function findText() {
  const article = $("#reading"),
    input = $("#findText");
  let results = [],
    index = 0;
  function show(n) {
    results[index]?.classList.remove("current");
    index = results.length ? (n + results.length) % results.length : 0;
    $("#matches").textContent = results.length
      ? num(index + 1) + " / " + num(results.length)
      : input.value
        ? "۰"
        : "";
    results[index]?.classList.add("current");
    results[index]?.scrollIntoView({ block: "center" });
  }
  input.oninput = () => {
    results.forEach((el) => el.replaceWith(el.textContent));
    article.normalize();
    results = [];
    const query = input.value.trim();
    if (query) {
      const walker = document.createTreeWalker(article, NodeFilter.SHOW_TEXT);
      const nodes = [];
      while (walker.nextNode()) nodes.push(walker.currentNode);
      const regex = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "giu");
      for (const node of nodes) {
        if (node.parentElement.closest("button")) continue;
        const fragment = document.createDocumentFragment();
        let pos = 0;
        for (const m of node.data.matchAll(regex)) {
          const mark = document.createElement("mark");
          mark.textContent = m[0];
          results.push(mark);
          fragment.append(node.data.slice(pos, m.index), mark);
          pos = m.index + m[0].length;
        }
        if (pos) {
          fragment.append(node.data.slice(pos));
          node.replaceWith(fragment);
        }
      }
    }
    show(0);
  };
  input.onkeydown = (e) => {
    if (e.key === "Enter") show(index + (e.shiftKey ? -1 : 1));
  };
  $("#nextMatch").onclick = () => show(index + 1);
  $("#prevMatch").onclick = () => show(index - 1);
}
function formatArticle(article) {
  const headings = all("h1,h2,h3,h4", article);
  if (headings.length) {
    $("#toc").hidden = false;
    $("#toc").onclick = () => {
      panel(
        "در این درس",
        headings.map((h, n) => `<button data-heading="${n}">${title(h.textContent)}</button>`).join(""),
      );
      all("[data-heading]").forEach(
        (b) =>
          (b.onclick = () => {
            $("#panel").close();
            headings[b.dataset.heading].scrollIntoView();
          }),
      );
    };
  }
  for (const table of all("table", article)) {
    const wrap = document.createElement("div");
    wrap.className = "tableWrap";
    table.replaceWith(wrap);
    wrap.append(table);
  }
  for (const pre of all("pre", article)) {
    pre.insertAdjacentHTML("beforebegin", button("snippet", "copy", "کپی کد", "کپی کد"));
    pre.previousElementSibling.onclick = () => copy(pre.textContent);
  }
  for (const block of all("p,li,th,td,h1,h2,h3,h4,blockquote", article)) block.dir = "auto";
  findText();
}
function persist(s) {
  if (session !== s) return;
  const { c, i, v, player, base } = s;
  const seconds = Math.floor(player?.currentTime || 0);
  if (seconds > 0) set(base + "media", seconds);
  const fraction = s.ready
    ? Math.min(1, Math.max(0, scrollY / Math.max(1, document.documentElement.scrollHeight - innerHeight)))
    : 0;
  if (s.ready) set(base + s.text, fraction);
  const position =
    seconds && v === "media"
      ? `${num(Math.floor(seconds / 60))} دقیقه و ${num(seconds % 60)} ثانیه`
      : s.ready
        ? num(Math.round(fraction * 100)) + "٪ از " + kinds[s.text]
        : "";
  set(
    "ravin-last-" + c.id,
    JSON.stringify({ id: i.id, title: i.title, view: v, position, time: Date.now() }),
  );
}
export function stop(next) {
  if (!session) return;
  persist(session);
  const { player, abort } = session;
  const resume = next === session.i && player && !player.paused;
  abort.abort();
  session = null;
  if (player) {
    player.pause();
    player.removeAttribute("src");
    player.load();
  }
  root().replaceChildren();
  document.body.classList.remove("focused");
  return resume;
}
function setupPlayer(s) {
  const { player, i, base } = s;
  player.onloadedmetadata = () => {
    if (session !== s) return;
    const t = Number(get(base + "media"));
    if (t > 0 && t < player.duration - 1) player.currentTime = t;
    if (s.resume) player.play().catch(() => {});
  };
  player.onerror = () => {
    if (session !== s) return;
    $("#mediaBox").innerHTML =
      '<p role="alert">فایل روی این سرور موجود نیست یا مرورگر نمی‌تواند آن را پخش کند.</p>';
  };
  const speed = $("#speed");
  speed.value = get("ravin-speed", "1");
  speed.onchange = () => {
    player.playbackRate = Number(speed.value) || 1;
    set("ravin-speed", player.playbackRate);
  };
  player.src = i.local_url;
  speed.onchange();
  player.ontimeupdate = () => {
    const interval = Math.floor(player.currentTime / 5);
    if (interval !== s.interval) {
      s.interval = interval;
      persist(s);
    }
  };
  player.onpause = () => persist(s);
}
async function read(s) {
  const { i, text, abort } = s;
  const article = $("#reading"),
    artifact = i.artifacts[text];
  try {
    const response = await fetch(artifact.url, { cache: "no-store", signal: abort.signal });
    if (!response.ok) throw Error(response.status);
    const source = await response.text();
    if (session !== s) return;
    if (artifact.format === "markdown" || (!artifact.format && text !== "transcript")) {
      article.innerHTML = md.render(source);
    } else {
      article.classList.add("plain");
      article.textContent = source;
    }
    formatArticle(article);
    await document.fonts.ready;
    if (session !== s) return;
    const fraction = Number(get(s.base + text));
    if (fraction > 0) window.scrollTo(0, fraction * (document.documentElement.scrollHeight - innerHeight));
    s.ready = true;
    persist(s);
  } catch (e) {
    if (session !== s) return;
    article.innerHTML = "<p>بارگذاری متن انجام نشد.</p><button>تلاش دوباره</button>";
    $("button", article).onclick = () => read(s);
  }
}
export function start(c, i, requested, art, resume) {
  const resources = texts(i),
    playable = media(i);
  const tabs = [...(playable ? ["media"] : []), ...resources, "files"];
  const v = tabs.includes(requested) ? requested : tabs[0];
  const text = v === "media" ? resources[0] : resources.includes(v) ? v : null;
  const list = items(c),
    n = list.indexOf(i);
  const adjacent = (item, prev) =>
    item
      ? `<a href="${lessonURL(c, item)}">${icon(prev ? "right" : "left")}${prev ? "قبلی" : "بعدی"}</a>`
      : "";
  const labels = { ...kinds, media: "پخش", files: "فایل و جزئیات" };
  root().innerHTML = `<div data-id="${esc(i.id)}">
    <div class="bar readerHead"><a href="${courseURL(c)}#">${icon("right")} فهرست دوره</a>
      <div class="tools">${controls(c, i, true)}${button("share", "share", "اشتراک‌گذاری درس")}
      ${text ? button("settings", "type", "تنظیمات مطالعه") + button("focus", "focus", "مطالعهٔ متمرکز", "", "aria-pressed=false") : ""}</div></div>
    <div class="readerTitle">${art}<div><small>${title(c.fullname)} / ${title(i.section)}</small><h1>${title(i.title)}</h1></div></div>
    <div class="bar tabBar"><nav>${tabs.map((k) => `<a href="${lessonURL(c, i, k)}" ${k === v ? 'aria-current="page"' : ""}>${labels[k]}</a>`).join("")}</nav>
      <nav>${adjacent(list[n - 1], true)}${adjacent(list[n + 1], false)}</nav></div>
    <div class="study ${playable && text ? "split" : ""}">
      ${
        playable
          ? `<section id="mediaBox"><${i.kind} controls playsinline preload="metadata"></${i.kind}>
        <label>سرعت پخش <select id="speed" dir="ltr">${[0.5, 0.75, 1, 1.25, 1.5, 1.75, 2].map((x) => `<option value="${x}">${x}×</option>`).join("")}</select></label></section>`
          : ""
      }
      ${
        text
          ? `<section class="paper">
        <div class="readTools">${button("toc", "list", "فهرست تیترها", "", "id=toc hidden")}
        <input id="findText" type="search" placeholder="جست‌وجو در ${kinds[text]}" aria-label="جست‌وجو در متن">
        <small id="matches" aria-live="polite"></small>
        ${button("prev", "right", "نتیجهٔ قبل", "", "id=prevMatch")}${button("next", "left", "نتیجهٔ بعد", "", "id=nextMatch")}</div>
        ${i.state?.[text] === "stale" ? "<em>این متن ممکن است با نسخهٔ فعلی مطابقت نداشته باشد.</em>" : ""}
        <article id="reading" dir="rtl">در حال بارگذاری…</article></section>`
          : ""
      }
      ${v === "files" ? `<section>${primary(i)}${details(i)}</section>` : ""}
    </div></div>`;
  window.scrollTo(0, 0);
  $("#main").focus({ preventScroll: true });
  const s = (session = {
    c,
    i,
    v,
    text,
    resume,
    player: $("#mediaBox video,#mediaBox audio"),
    abort: new AbortController(),
    base: "ravin-pos-" + key(c, i) + "-",
  });
  if (s.player) setupPlayer(s);
  persist(s);
  if (text) {
    style();
    $('[data-do="settings"]').onclick = settings;
    $('[data-do="focus"]').onclick = (e) => {
      e.currentTarget.setAttribute("aria-pressed", document.body.classList.toggle("focused"));
    };
    read(s);
  }
}
let timer;
window.addEventListener("scroll", () => {
  if (!session) return;
  clearTimeout(timer);
  const s = session;
  timer = setTimeout(() => persist(s), 200);
});
window.addEventListener("pagehide", () => {
  if (session) {
    persist(session);
    session.player?.pause();
  }
});
