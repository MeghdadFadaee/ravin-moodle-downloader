import io
import shutil
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from scripts.configure_sharing import configure

PUBLIC = Path(__file__).resolve().parents[1] / "public"
BASE = "https://library.test/"


class SharingTests(unittest.TestCase):
    def test_static_preview(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("index.html", "course.html"):
                shutil.copy(PUBLIC / name, root)
            for url in ("http://example.test", "https://user:pass@example.test", "https://x.test?q=1"):
                with self.assertRaises(ValueError):
                    configure(root, url)
            configure(root, BASE)
            configure(root, BASE + "demo")
            for path in root.glob("*.html"):
                head = path.read_text().split("</head>")[0]
                self.assertEqual(head.count(BASE + "demo/assets/share.png"), 2)
                self.assertIn("summary_large_image", head)
                self.assertIn('property="og:url" content="https://library.test/demo/"', head)
            sizes = {f"icon-{n}": (n, n) for n in (16, 32, 180, 192, 512)}
            for name, size in dict(sizes, share=(1200, 630)).items():
                data = (PUBLIC / "assets" / (name + ".png")).read_bytes()
                self.assertEqual(struct.unpack(">II", data[16:24]), size)


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        if not Path(pw.chromium.executable_path).exists():
            raise unittest.SkipTest("Playwright Chromium is not installed")
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(4000)
        self.errors = []
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        self.page.route("**/*", self.respond)
        self.course = dict(id=1, fullname="آشنایی با شبکه Network+", shortname="CS",
                           activity_count=6, section_count=1, file_count=3, downloaded_count=2,
                           summary_pdf=dict(url="guide.pdf", state="stale", summary_count=2))
        summary = dict(url="summary.md", format="markdown")
        self.items = [
            dict(id="ABC", kind="video", title="درس شبکه و پروتکل TCP/IP", status="missing",
                 artifacts=dict(summary=summary, transcript=dict(url="transcript.txt")),
                 state=dict(transcript="stale")),
            dict(id="two", kind="quiz", activity_type="quiz", status="online", title="آزمون"),
            dict(id="three", kind="video", status="downloaded", title="ویدئو", filename="new.mp4",
                 local_url="new.mp4", artifacts=dict(summary=summary), file_versions=[
                     dict(filename="new.mp4", state="current", url="new.mp4"),
                     dict(filename="old.mp4", state="archived", url="old.mp4", mimetype="video/mp4"),
                     dict(filename="old.pdf", state="archived", url="old.pdf")]),
            dict(id="four", kind="audio", status="downloaded", title="صوت", local_url="sound.wav"),
            dict(id="five", kind="assessment", assessment_status="active", title="فعال",
                 artifacts=dict(questions=summary)),
            dict(id="six", kind="document", title="جزوه", status="partial", local_bytes=100),
        ]
        self.courses = [self.course]

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def respond(self, route):
        url = urlsplit(route.request.url)
        path = url.path.lstrip("/")
        if url.hostname != "library.test":
            self.errors.append("external request")
            return route.abort()
        if path in ("index.html", "course.html") or path.startswith("assets/"):
            return route.fulfill(path=PUBLIC / path)
        if path == "courses/catalog.json":
            return route.fulfill(json=dict(courses=self.courses, stats={}))
        if path == "courses/1/manifest.json":
            section = dict(name="مبانی", items=self.items)
            return route.fulfill(json=dict(course=dict(self.course, sections=[section])))
        if path == "sound.wav":
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as stream:
                stream.setparams((1, 2, 8000, 0, "NONE", ""))
                stream.writeframes(bytes(160000))
            return route.fulfill(body=buffer.getvalue(), content_type="audio/wav")
        if path == "summary.md":
            return route.fulfill(body=(
                "## عنوان فارسی\n\n| عدد | IP |\n| --- | --- |\n| ۱۲۳ | 127.0.0.1 |\n\n"
                "```sh\npython -V\n```\n\n<script>alert(1)</script>\n\n"
                "![no](https://external.test/a.png)\n\n" + "شبکه Network+\n\n" * 50
            ), content_type="text/plain")
        if path == "transcript.txt":
            return route.fulfill(body="متن فارسی و English", content_type="text/plain")
        return route.fulfill(status=404)

    def test_layout(self):
        p = self.page
        for color in ("dark", "light"):
            p.emulate_media(color_scheme=color)
            for width in (360, 390, 768, 1024, 1440):
                p.set_viewport_size(dict(width=width, height=800))
                for path, selector in (("index.html", ".cardTop"), ("course.html?id=1", ".lessonTitle"),
                                       ("course.html?id=1#item=ABC&view=summary", "#reading table")):
                    with self.subTest(width=width, path=path, theme=color):
                        p.goto(BASE + path)
                        first = p.locator(selector).first
                        first.wait_for()
                        p.evaluate("document.fonts.ready")
                        self.assertLess(first.bounding_box()["y"], 760)
                        self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), width)
                        self.assertEqual(p.locator("html").get_attribute("data-theme"), color)

    def test_search_reader_progress_and_resume(self):
        p = self.page
        p.goto(BASE + "index.html")
        p.locator("[data-do=list]").click()
        self.assertIn("قدیمی", p.locator(".card").inner_text())
        p.locator("#header input").fill("شبكه")
        p.locator("#results a").first.click()
        p.wait_for_selector("#reading pre code")
        self.assertEqual(p.locator("#reading img,#reading script").count(), 0)
        p.fill("#findText", "شبکه")
        self.assertEqual(p.locator("mark").count(), 50)
        p.click("#reader [data-do=mark]")
        p.check("#reader .complete input")
        p.evaluate("scrollTo(0,1000)")
        p.wait_for_function("JSON.parse(localStorage['ravin-last-1']).position && Number(localStorage['ravin-pos-1-ABC-summary'])>0")
        p.goto(BASE + "index.html")
        p.click(".resume")
        p.wait_for_function("scrollY>0")
        self.assertTrue(p.is_checked("#reader .complete input"))
        p.click("#reader [href$=transcript]")
        p.wait_for_selector("#reading.plain")
        p.go_back()
        p.wait_for_selector("#reading table")
        p.click("[data-do=saved]")
        p.wait_for_selector("#marks a")

    def test_archives_quiz_and_unavailable_media(self):
        p = self.page
        p.goto(BASE + "course.html?id=1")
        p.select_option("#filter", "assessment")
        self.assertEqual(p.locator(".lesson").count(), 2)
        self.assertNotIn("سؤالات", p.locator("#rows").inner_text())
        p.select_option("#filter", "all")
        p.fill("#outline input[type=search]", "old.mp4")
        p.click("[data-do=details]")
        self.assertIn("نسخهٔ فعلی", p.locator(".more").inner_text())
        self.assertTrue(p.locator(".more a").get_attribute("href").endswith("old.pdf"))
        p.click("[data-archive]")
        self.assertEqual(p.locator("dialog video").get_attribute("src"), "old.mp4")
        p.keyboard.press("Escape")
        p.click(".lessonTitle")
        p.wait_for_selector("#mediaBox [role=alert]")
        p.wait_for_selector("#reading table")
        p.click(".readerHead a")
        p.wait_for_selector(".lessonTitle")
        self.assertEqual(p.locator(".lesson").count(), 1)

    def test_play_and_stop_audio(self):
        p = self.page
        p.goto(BASE + "course.html?id=1#item=four&view=media")
        p.select_option("#speed", "1.5")
        p.locator("audio").evaluate("a=>{window.testAudio=a;return a.play()}")
        p.wait_for_function("testAudio.currentTime>1")
        p.click(".readerHead a")
        p.wait_for_function("testAudio.paused && !testAudio.hasAttribute('src')")
        self.assertGreaterEqual(int(p.evaluate("localStorage['ravin-pos-1-four-media']")), 1)

    def test_empty_and_large(self):
        self.courses = []
        self.page.goto(BASE + "index.html")
        self.page.wait_for_selector("#cards p")
        self.items = [dict(self.items[0], id=n, title="آزمون " + str(n)) for n in range(242)]
        self.page.goto(BASE + "course.html?id=1")
        self.page.wait_for_selector(".chapter")
        self.assertEqual(self.page.locator(".lesson").count(), 242)
        self.page.fill("#outline input[type=search]", "۲۴۱")
        self.assertEqual(self.page.locator(".lesson").count(), 1)

    def test_video_with_summary_and_reader_controls(self):
        p = self.page
        # Generate a playable clip in memory without a codec or fixture on disk.
        clip = p.evaluate("""async () => {
            const canvas = document.createElement('canvas');
            const stream = canvas.captureStream(12);
            const recorder = new MediaRecorder(stream, {mimeType:'video/webm'});
            const chunk = new Promise(resolve => recorder.ondataavailable = e => resolve(e.data));
            recorder.start();
            canvas.getContext('2d').fillRect(0,0,120,120);
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            recorder.stop();
            const data = await chunk;
            return Array.from(new Uint8Array(await data.arrayBuffer()));
        }""")
        p.route(BASE + "new.mp4", lambda r: r.fulfill(body=bytes(clip), content_type="video/webm"))
        self.items = [self.items[2]]
        p.goto(BASE + "course.html?id=1")
        p.click("[data-play]")
        p.wait_for_function("document.querySelector('video')?.readyState >= 2")
        p.wait_for_selector(".split #reading table")
        p.click("[data-do=focus]")
        self.assertFalse(p.is_visible("#mediaBox"))
        p.click("[data-do=settings]")
        p.locator("[data-pref=size]").press("ArrowRight")
        self.assertEqual(p.locator("#reading").evaluate("a=>getComputedStyle(a).fontSize"), "20px")
        p.keyboard.press("Escape")
        p.click("#toc")
        p.click("[data-heading]")
        p.click("[data-do=focus]")
        self.assertTrue(p.is_visible("#mediaBox"))

    def test_chapter_position_and_old_completion(self):
        self.items = [dict(self.items[0], id=n, title="شبکه " + str(n)) for n in range(40)]
        p = self.page
        p.add_init_script("localStorage.setItem('ravin-complete-1-30','1')")
        p.goto(BASE + "course.html?id=1")
        p.fill("#outline input[type=search]", "شبكه")
        p.select_option("#filter", "summary")
        row = p.locator('[data-id="30"]')
        self.assertTrue(row.locator("input").is_checked())
        row.scroll_into_view_if_needed()
        position = p.evaluate("scrollY")
        self.assertGreater(position, 0)
        row.locator(".lessonTitle").click()
        p.wait_for_selector("#reading table")
        p.click(".readerHead a")
        p.wait_for_selector("#outline")
        self.assertAlmostEqual(p.evaluate("scrollY"), position, delta=5)
        self.assertEqual(p.input_value("#filter"), "summary")
        self.assertEqual(p.input_value("#outline input[type=search]"), "شبكه")
