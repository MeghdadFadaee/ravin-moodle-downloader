# Ravin Moodle Downloader

A small command-line client for scanning authorized Moodle courses, downloading, transcribing, and summarizing their files, and browsing them in a private static learning library. It defaults to Ravin Academy and can target another Moodle base URL with `--site`.

The client tries Moodle's mobile API first, falls back to its authenticated web interface, and can establish a real browser session for sites protected by Cloudflare.

> [!IMPORTANT]
> Use this tool only for courses and files your account may access. Respect LMS terms, instructor permissions, and copyright. The project does not bypass enrollment, DRM, or access controls.

## Install

Requirements:

- Python 3.10 or newer
- An active enrollment on the target Moodle site
- Zen, Firefox, Chrome, Chromium, or Brave for automatic browser login
- FFmpeg when using local Whisper transcription
- A logged-in Codex CLI installation when generating summaries

From the repository root:

```bash
python3 -m pip install .
```

This installs the `ravin` command, browser automation, and shell completion support. The equivalent module entry point is `python3 -m ravin`.
After updating the checkout, run the same install command in your active virtual environment to update an existing installation. Check the installed version with `ravin --version`.

### Shell tab completion

Install completion once for your shell:

```bash
ravin completion bash --install
```

For Zsh (the default shell on current macOS):

```zsh
ravin completion zsh --install
```

Open a new terminal afterward. The command saves a managed setup block in
`~/.bashrc` (`~/.bash_profile` on macOS) or `~/.zshrc` (honoring `ZDOTDIR`).
Running it again updates the block without duplicating it or replacing other
settings. It uses the Python environment where you ran the setup, so completion
also loads before you activate that environment. Rerun setup if you move or
replace the environment. Package installation itself does not edit shell settings.

To enable completion only in the current session, use
`eval "$(ravin completion bash)"`, or `eval "$(ravin completion zsh)"` in Zsh
with `compinit` initialized.

Press Tab to complete commands, options, choice values such as
`ravin transcribe --device`, and file paths. Completion uses the current command
definitions and does not log in or contact the LMS.

Whisper and PyTorch are large, platform-specific dependencies, so install them only on the machine that will transcribe media:

```bash
brew install ffmpeg
python3 -m pip install '.[transcribe]'
```

## Quick start

```bash
ravin login
ravin scan
ravin download COURSE_ID
ravin transcribe COURSE_ID
ravin summarize COURSE_ID
ravin questions
ravin recording
ravin export
ravin import EXPORT_URL
ravin serve --open
```

## Sync the public library to Termux

Sync `public/` to an SSH host without transferring video files. Provide
your destination at runtime and preview the changes first:

```bash
ravin sync-public --dry-run \
  --destination 'user@example-host:/path/to/project/public/'
```

Then perform the sync:

```bash
ravin sync-public \
  --destination 'user@example-host:/path/to/project/public/'
```

You can alternatively set `SYNC_PUBLIC_DESTINATION` in your local shell. The
command does not remove remote files by default; pass `--delete` when an exact
mirror of non-video files is required.

The original `./sync-public.sh` entry point remains available for compatibility.

## Compare a public library with a backup

Scan Moodle first if you want to compare its latest activity list with the backup:

```bash
ravin scan
ravin compare-public --backup 'ssh-alias:/path/to/backup/public'
```

For SSH backups, Ravin uses compressed SFTP to copy only the catalog and course
manifests to a temporary directory. It checks matching file paths using one
read-only SSH shell session. Use `--manifest-only` for an SFTP-only account or
to compare metadata without checking file paths. You can also pass a
local backup directory, or set `SYNC_PUBLIC_DESTINATION` and omit `--backup`.
Use `--public PATH` for another local library and pass course IDs to limit the
comparison and manifest transfers.

The report groups files by Moodle activity ID so reordering or moving an activity
doesn't count as removing and adding it. It reports activities found only on one side,
changes in recorded metadata and learning state, and suggested commands for local
downloads or study artifacts. Use `--json` for machine-readable output. The report
reflects the last saved manifests on each side. By default, suggested downloads
exclude files with matching course and activity IDs, filenames and known sizes
whose paths still exist on the backup. The path check does not verify file
contents or discover unlisted backup files.

To act on a suggested download, use the activity IDs from the report:

```bash
ravin download 44 --activity 101 --activity 102 \
  --skip-backed-up 'ssh-alias:/path/to/backup/public'
```

Preview the full course before downloading:

```bash
ravin download 44 --dry-run --skip-backed-up 'ssh-alias:/path/to/backup/public'
```

The preview reads the current Moodle file list and checks local and backup files.
It lists files Ravin would download or try to resume and counts skipped files.
It leaves course files and manifests untouched. Use `--activity` to preview
selected activities or `--json` for machine-readable output.

This keeps the normal skip and resume behavior and leaves backup-only copies on
the backup. For a known replacement that has the same filename and size, run a
targeted download with `--overwrite` and omit `--skip-backed-up`. Comparison leaves both libraries
untouched. Updating a backup is a separate step, and `sync-public` still requires
rsync on both machines.

## Verify a public library or backup

```bash
ravin verify-public
ravin verify-public /path/to/another/public
ravin verify-public 'ssh-alias:/path/to/backup/public' --json
```

Verification checks manifest links, file sizes and recorded modification times.
It checks transcript and summary metadata against their recorded sources and
verifies SHA-256 digests where recorded, including the input summaries for a
course PDF. The default target is `public/` and neither library is modified.
Missing metadata sources are reported, even when their media files were
intentionally offloaded. Files outside the catalog and its referenced metadata
are outside the scope of the check.

For SSH targets, Ravin reads the manifests over SFTP and checks the files on
the server with `stat` and a SHA-256 tool. It reads only the needed metadata
and summary text back, so it can verify a backup without transferring course
media or requiring rsync. The exit status is 1 if it finds an issue or
cannot complete the check.

The report starts with a pass or needs-attention status and counts issues by
type. An interactive terminal shows progress for the file checks and source
checksums on stderr as each SSH batch completes. JSON output includes the status, counts, and each
issue's category.

Use `--repair-timestamps` to restore recorded modification times after an
older copy changed them:

```bash
ravin verify-public 'ssh-alias:/path/to/backup/public' --repair-timestamps
```

Ravin only repairs a file when it matches the recorded size and any recorded
checksum, and the recorded timestamps agree. It leaves file contents and
manifests alone. Older SSH hosts with BusyBox `touch` may also update the
file's access time. JSON output records the previous and restored modification
times for each repair.

To repair a library from a trusted copy of the same library:

```bash
ravin verify-public /path/to/repair --repair-from 'ssh-alias:/path/to/backup/public'
```

Either location can be local or SSH. Ravin restores matching paths for missing
or damaged files and metadata, checks the trusted copy against the target's
recorded size and checksum when available, and verifies the target again.
If the catalog is unreadable, Ravin uses the trusted copy's catalog. Files
without a usable matching copy remain in the report. Choose this mode only
when you intend to bring back missing media, including intentionally
offloaded files.

Use `--repair-pdfs` to rebuild missing or stale course PDFs from the target's
existing summaries. This also runs as part of `--repair-from`. PDF generation
requires the PDF extra and Playwright Chromium on the machine running Ravin.
Repair replaces individual files after staging them and publishes regenerated
PDF metadata after the PDF.

`scan` replaces the former separate course-listing, file-listing, and library-generation commands. It reads the LMS structure, reconciles everything already present on disk, and writes the JSON manifests consumed by the static site.

When an LMS activity redirects to a file, online scanning uses the file's response headers. Use `ravin download COURSE_ID` to transfer the file contents.

Scan only selected courses or print machine-readable results:

```bash
ravin scan 44 45
ravin scan 44 --json
```

Check downloads and learning artifacts without logging in or contacting the LMS:

```bash
ravin scan --offline
```

## Authentication and `.env`

`ravin login` opens a persistent, Git-ignored browser profile. For Ravin Academy it begins at `https://lms.ravinacademy.com/`, follows the Moodle launch into `training.ravinacademy.com`, and stores the resulting User-Agent and cookies in `.env`.

If the account portal shows a CAPTCHA, complete the login in that browser window.
The command waits for you and does not submit the CAPTCHA form automatically.
It first checks the persistent browser's existing Moodle session. If login is
needed, it clicks the dashboard's course or **Offline class** link once (including
links in closed dropdowns), follows a newly opened login tab, and recognizes the
new Moodle theme without requiring a logout link. If the portal rejects a sign-in
key, the command does not replay that key or repeatedly launch single sign-on.
If Ravin rejects a Firefox/Zen transfer, the command switches to Chromium with the
existing authorized portal session. Later logins reuse that separate persistent
Chromium profile. Install the Chromium browser once if it is not already available:

```bash
python -m playwright install chromium
```

Logging in through Codex's internal browser does not refresh the separate session
used by this command. After a site update or rejected session, run `ravin login`
and then `ravin scan` to scan all enrolled courses.

Missing credentials are requested interactively. You can also copy [`.env.example`](.env.example) and fill it yourself:

```dotenv
RAVIN_USERNAME="your username"
RAVIN_PASSWORD="your password"
RAVIN_LOGIN_URL="https://lms.ravinacademy.com/"
RAVIN_USER_AGENT="the complete browser User-Agent"
RAVIN_COOKIE="the complete browser Cookie header"
```

`.env` is Git-ignored and written with owner-only permissions. Never commit or share it, the browser profile, your password, or your Cookie value.

Saved sessions are checked before use. If one expires or Cloudflare rejects it, Ravin opens the authentication browser and replaces the saved values. Useful alternatives are:

```bash
ravin --refresh-session scan
ravin --manual-session --refresh-session scan
ravin --web-only --username YOUR_USERNAME scan
```

## Downloads and activity bundles

Download a course with:

```bash
ravin download 44
```

Files are stored directly under `public/courses/<course-id>/content/`. Each LMS activity has one sortable, title-independent bundle named:

```text
SECTION_NUMBER--ACTIVITY_POSITION--ACTIVITY_ID
```

Original filenames stay unchanged in the bundle's `files/` directory. Interrupted downloads use a `.part` suffix and resume with HTTP byte ranges. Completed files are skipped unless `--overwrite` is supplied.

The final activity ID is the bundle's stable identity. If an instructor inserts, removes, or reorders sections or activities, an online scan automatically rekeys the complete local bundle to the LMS's current section and position before checking its state. An offline scan performs the same repair from the latest saved manifest. This preserves downloads and generated artifacts instead of reporting them missing or downloading duplicates. If both the old and current paths already contain data, Ravin safely merges them, keeps the current LMS layout authoritative, deduplicates identical files, and archives conflicting older versions.

When an instructor replaces a resource, the manifest treats the filename currently published by Moodle as the **current** version and keeps other local files as **archived** versions. A replacement with the same filename and a different known size is downloaded automatically; `--overwrite` can force a same-name refresh when Moodle does not report a size. In both cases the existing file is preserved under `files/archive/` before the new download takes its place.

The library's main Play or Open action always uses the current file. Older files remain available in an expandable archived-version list. If a transcript was generated from an archived file, both it and its dependent summary are marked stale; run `ravin transcribe COURSE_ID` and then `ravin summarize COURSE_ID` to regenerate them for the current file.

An activity can also contain generated study material:

```text
artifacts/
├── transcript.fa.txt
├── transcript.meta.json
├── summary.fa.md
├── summary.meta.json
└── questions.fa.md
```

The scanner reports each applicable file, transcript, summary, and assessment as `missing`, `partial`, `complete`, `stale`, or `error`. Each course includes an ordered **Next** section with copyable commands for downloads, transcription, summaries, and exam questions; missing live-class recordings are shown separately as optional work. Non-applicable states are recorded as `not_applicable`. Transcript freshness is checked against its source file metadata; summary freshness is checked against the transcript hash.

Empty LMS resource activities that expose no actual file are not counted as downloads. Older files saved with broken UTF-8 header names are recognized in place without renaming or altering their contents. After `ravin download`, the command says how many LMS entries it checked and prints the same reconciled status and next actions instead of claiming every existing file was newly downloaded.

The downloader updates the course manifest after every completed file. A final offline scan reconciles all totals, so an interrupted run still retains useful progress.

## Course exports

Create a timestamped ZIP from every local course:

```bash
ravin export
```

By default, the archive is written to a path such as `public/exports/2026-08-13_14-35-22.zip`. Each run therefore produces a versioned file that can be downloaded directly from `/exports/2026-08-13_14-35-22.zip` when `public/` is your web server's document root. Generated exports are ignored by Git.

Videos are excluded by default, including archived video versions. The ZIP still contains the course catalog and manifests, documents, compressed attachments, audio, transcripts, summaries, exam questions and attachments, recording metadata, and other non-video course files. Partial downloads and transient lock files are omitted.

Include current and archived videos when you need a complete backup:

```bash
ravin export --include-videos
```

Choose a different destination with `--output`:

```bash
ravin export --output ~/Backups/ravin-courses.zip
```

The archive always contains a top-level `courses/` directory, so it can be extracted into a compatible `public/` web root. Exports are built beside the destination and installed atomically; an interrupted run does not leave a broken ZIP. The destination must be outside `public/courses/`; use `--output` when you do not want an export exposed by the library server.

### Restore or update from an export

Import directly from another library server or backup location:

```bash
ravin import https://mirror.example/exports/2026-08-13_14-35-22.zip
```

The import is additive. Local files that are not present in the ZIP remain in place, while files at matching paths are replaced by the versions from the ZIP. Ravin downloads and fully validates the archive before changing local course data, rejects unsafe paths, merges each file atomically, and automatically runs an offline scan afterward. This makes the command suitable for restoring a backup or updating a mirror/clone.

Use `--public PATH` for another library root, `--timeout SECONDS` for slow servers, or `--json` for machine-readable import and scan results. The URL must point directly to an export ZIP over HTTP or HTTPS.

## Exam questions and answers

Final exams can be declared independently of Moodle in
`public/courses/COURSE_ID/assessments.json`. This keeps exams visible when Moodle hides the
quiz activity and preserves them across later online scans. A local exam may optionally set
`activity_id` to link it to a Moodle quiz:

```json
{
  "schema_version": 1,
  "assessments": [
    {
      "id": "final-exam",
      "type": "final",
      "title": "Final exam",
      "status": "ended",
      "activity_id": 6126
    }
  ]
}
```

Supported statuses are `upcoming`, `active`, `ended`, and `unavailable`. Only ended exams
may receive published questions and answers. Do not place active exam material anywhere
under `public/`: hiding it in the interface would not prevent direct access to the file.

Unlinked local exam material is stored in a stable course-level bundle:

```text
public/courses/44/assessments/final-exam/
├── files/
└── artifacts/questions.fa.md
```

Start the interactive import wizard:

```bash
ravin questions
```

For a declared course-level final exam, use the dedicated shortcut:

```bash
ravin final-exam
```

The wizard:

1. Lists local courses that contain exams.
2. Lists the selected course's exams and their current question status.
3. Prompts for the UTF-8 Markdown questions-and-answers file.
4. Prompts for an optional original exam PDF.

You can enter either a displayed list number, a Moodle activity ID, or a local assessment ID
such as `final-exam`. File paths can be pasted or dragged into the terminal.

For scripting, all values can still be passed directly:

```bash
ravin questions 44 5679 ~/Downloads/questions.fa.md \
  --file ~/Downloads/5679.pdf
```

The command finds the quiz in the course manifest and creates the correct ordered bundle automatically. For the example above, it writes:

```text
public/courses/44/content/026--001--5679/
├── files/5679.pdf
└── artifacts/questions.fa.md
```

Use `--file` more than once when an exam has multiple attachments. The attachment is optional when only updating questions or answers:

```bash
ravin questions 44 5679 revised-questions.fa.md
```

The import is local and requires no LMS login. Files are written atomically, the original attachment names are preserved, and the course manifest is refreshed immediately so the library exposes the exam under its **Questions** button.

## Live-class recordings

Add a video you recorded or received for a Moodle live-class activity with:

```bash
ravin recording
```

The wizard lists courses with live classes, lets you select the class, and prompts for the local video. You can paste or drag a path into the terminal, including an unquoted path containing spaces. For scripting, provide all values directly:

```bash
ravin recording 44 5097 ~/Downloads/group-a-class.mp4
```

The video is copied into the live class's ordered activity bundle and appears in the library as its current playable file. Re-importing the same filename preserves the previous copy under `files/archive/`; importing a differently named recording keeps the previous file as an archived version. The selected current recording survives later online scans.

Imported recordings use the normal media pipeline:

```bash
ravin transcribe 44
ravin summarize 44
```

If a recording is replaced, any transcript and summary generated from the older version are marked stale and will be regenerated by those commands.

## Whisper transcription

After downloading a course, transcribe its video and audio in LMS order:

```bash
ravin transcribe 44
```

The command reads local course manifests and does not contact or log in to the LMS. With no course IDs it processes all local courses:

```bash
ravin transcribe
```

Each successful lesson produces `artifacts/transcript.fa.txt` and portable `artifacts/transcript.meta.json`. The course manifest and global catalog are reconciled after every file, so the transcript becomes available in the library immediately.

Long runs are designed to resume safely:

- Existing output is skipped only when its source size and modification time, Whisper model, and language still match.
- FFprobe validates the audio stream before Whisper starts.
- Each failed validation or transcription is retried twice by default, for three total attempts.
- A permanently failed lesson is recorded and the next lesson still runs.
- Transcript and metadata writes are atomic, so interruption cannot leave a completed-looking partial file.
- macOS sleep is prevented by default while transcription is active.
- `SIGINT` and `SIGTERM` preserve completed work and write an interrupted state for the next run.

Private run state, the final summary, and the append-only error log live under `.ravin/transcribe/`, outside the served `public/` directory. Rerun the same command to skip completed work and retry failures.

Useful options:

```bash
# Preview pending lessons without loading Whisper.
ravin transcribe 44 --dry-run

# Use a smaller model or automatic language detection.
ravin transcribe 44 --model small --language auto

# Replace even matching transcripts.
ravin transcribe 44 --overwrite

# Change the retry count or allow macOS to sleep.
ravin transcribe 44 --retries 4 --no-keep-awake
```

The defaults can also be stored in `.env`:

```dotenv
WHISPER_MODEL="large"
WHISPER_DEVICE="auto"
WHISPER_LANGUAGE="fa"
```

The `large` model needs substantial memory. Use `small` or `turbo` if the machine cannot load it. The first run may download model weights.

## Codex summaries

Generate Persian Markdown study guides from completed transcripts:

```bash
codex login
ravin summarize 44 --dry-run
ravin summarize 44
```

The command uses `codex exec` non-interactively with an ephemeral session, an empty temporary workspace, and a read-only sandbox. Transcript text is passed only through standard input as untrusted content, and Codex is instructed to return only a faithful Persian Markdown study guide without external research. The LMS is never contacted, and `.env` is not placed in the Codex workspace.

Each successful lesson produces `artifacts/summary.fa.md` and portable `artifacts/summary.meta.json`. Existing summaries are skipped when their transcript hash, size, and modification time still match. Use `--overwrite` to regenerate them.

Like transcription, summarization is safe to leave running:

- Each failed Codex invocation is retried twice by default, then the batch continues.
- Results and metadata are written atomically.
- Course manifests are refreshed after every success or failure.
- `SIGINT` and `SIGTERM` preserve completed work for the next run.
- macOS sleep is prevented during active batches by default.
- Missing transcripts are reported as unavailable and do not stop other lessons.

Private state and error logs live under `.ravin/summarize/`. Useful options include:

```bash
# Override the model selected by your Codex configuration.
ravin summarize 44 --model MODEL

# Regenerate fresh summaries, allow more retries, or change the per-attempt timeout.
ravin summarize 44 --overwrite --retries 4 --timeout 3600

# Allow macOS to sleep.
ravin summarize 44 --no-keep-awake
```

Set `CODEX_SUMMARY_MODEL` in `.env` to make a model override persistent. Leave it empty to use the model configured by Codex CLI.

## Course summaries PDF

Install PDF support once, then create a PDF for a course without an LMS login:

```bash
pip install 'ravin-moodle-downloader[pdf]'
python -m playwright install chromium
ravin pdf COURSE_ID
```

The command combines all non-empty local lesson summaries in chapter and lesson order,
preserving Markdown headings, lists, code, and tables. It embeds Vazirmatn Regular and
Bold and uses Chromium's Unicode shaping and bidirectional layout for Persian/Arabic
letters, Latin text, and Persian, Arabic, and Western digits. Digit characters are
preserved as written. Raw HTML and external images are disabled.

The PDF is saved to `public/courses/COURSE_ID/artifacts/summaries.fa.pdf` and linked
on the Library course card and course page immediately. Use `--public PATH` for
another library root or `--json` for machine-readable results. Re-running replaces
the PDF atomically. Scans mark its link outdated when summaries or their titles
change; re-run `ravin pdf COURSE_ID` to refresh it. Courses without summaries report
an error instead of producing an empty PDF. Only available summaries are included;
generate missing summaries with `ravin summarize COURSE_ID` first.

Bundled Vazirmatn fonts are distributed under the SIL Open Font License in
`src/ravin/fonts/OFL.txt`.

## Static learning library

The web interface is already present in the tracked `public/` directory. Generate or refresh its private data, then serve it:

```bash
ravin scan
ravin serve --open
```

The Persian RTL interface supports global course, chapter, lesson and filename search, cover and list layouts, and filters within each course. Open a lesson to watch or listen alongside summaries, transcripts and exam questions. The reader offers text search, a heading index, code copying, focus mode and typography controls. Expand resource details to access archived versions. The current media and older copies play separately.

Study progress is marked manually. Completion, bookmarks, theme, recent lessons, reading positions and playback times stay in this browser on this origin. Download counts reflect the latest scan. A mirror without videos can still display the available texts. Fonts, icons and markdown-it 14.3.4 are served locally with their licenses.

Direct lesson links use `course.html?id=44#item=ABC&view=summary`. Recipients need access to the same library. Both pages use a common social card without course details. To configure absolute Open Graph and X image URLs, run this after copying or syncing the UI to a deployment directory, including any URL prefix:

```bash
python3 scripts/configure_sharing.py --public /srv/library/public --base-url https://library.example/study/
```

This rewrites preview metadata in both HTML files. Local use requires no configuration. External previews require the page HTML and image to be reachable by the crawler. Keep private manifests, course files and exports access-controlled.

Browser tests use synthetic fixtures and Playwright Chromium. Install the browser with `python3 -m playwright install chromium` to include these tests.

The layout is:

```text
public/
├── index.html                 # tracked UI
├── course.html                # tracked UI
├── assets/                    # tracked scripts, CSS, fonts, icons and preview
└── courses/                   # Git-ignored private/generated data
    ├── catalog.json
    └── COURSE_ID/
        ├── manifest.json
        └── content/
            └── SECTION--POSITION--ACTIVITY/
                ├── files/
                └── artifacts/
```

Private `public/courses/` and `public/exports/` are ignored: contributors can safely commit changes to the shared HTML, CSS, and JavaScript without publishing their enrollments or downloaded material. Manifests never contain passwords, cookies, session tokens, protected file URLs, or machine-specific absolute paths.

### Nginx

Point Nginx at `public/`, not the repository root. Replace the example root with the absolute path to your clone:

```nginx
server {
    listen 8765;
    server_name localhost;

    root /absolute/path/to/easy-learn/public;
    index index.html;

    location / {
        try_files $uri $uri/ =404;
    }
}
```

After checking and reloading Nginx, open `http://localhost:8765/`. Because its document root is only `public/`, `.env`, source code, the browser profile, and Git metadata cannot be requested from the web server. Nginx handles byte-range media playback automatically.

### Previous layouts

When an older generated `library/courses.json` exists and `public/` has no manifests yet, the first `ravin scan` or `ravin download` performs a one-time migration. It moves the existing activity bundles into `public/courses/`, creates manifests, removes obsolete per-activity `item.json` files, and leaves downloaded media intact.

## Command reference

```text
ravin login
ravin scan [COURSE_ID ...] [--offline] [--json] [--public PATH]
ravin completion [bash|zsh] [--install]
ravin download COURSE_ID [--activity ID ...] [--skip-backed-up BACKUP] [--dry-run] [--overwrite] [--retries N] [--json] [--public PATH]
ravin transcribe [COURSE_ID ...] [--model MODEL] [--device DEVICE] [--language LANGUAGE]
ravin summarize [COURSE_ID ...] [--model MODEL] [--retries N] [--timeout SECONDS]
ravin questions [COURSE_ID] [ACTIVITY_OR_ASSESSMENT_ID] [QUESTIONS.md] [--file ATTACHMENT ...]
ravin final-exam [COURSE_ID] [QUESTIONS.md] [--file ATTACHMENT ...]
ravin recording [COURSE_ID] [ACTIVITY_ID] [VIDEO]
ravin export [--output ARCHIVE.zip] [--include-videos] [--public PATH]
ravin import URL [--timeout SECONDS] [--json] [--public PATH]
ravin sync-public [--destination USER@HOST:PATH] [--dry-run] [--delete] [--public PATH]
ravin compare-public [COURSE_ID ...] [--backup PATH_OR_SSH_DESTINATION] [--manifest-only] [--json] [--public PATH]
ravin verify-public [PATH_OR_SSH_DESTINATION] [--repair-timestamps] [--repair-pdfs] [--repair-from LIBRARY] [--json]
ravin serve [--host ADDRESS] [--port PORT] [--open] [--public PATH]
```

Authentication options such as `--site`, `--username`, `--refresh-session`, and `--manual-session` go before the command. Run `ravin --help` or `ravin COMMAND --help` for the complete reference.

## Development

The project uses a standard `src/` package layout:

```text
src/ravin/
├── cli.py          # commands and orchestration
├── auth.py         # environment and browser authentication
├── client.py       # Moodle API/web client and downloads
├── parsers.py      # Moodle HTML parsers
├── paths.py        # portable content paths and artifacts
├── catalog.py      # remote course catalog construction
├── scan.py         # manifests and local state reconciliation
├── transcribe.py   # resilient manifest-driven Whisper batches
├── summarize.py    # resilient Codex CLI study-guide batches
├── questions.py    # local exam-question and attachment imports
├── assessments.py  # durable course-level exam overlays
├── recordings.py   # local live-class recording imports
├── exporter.py     # atomic course ZIP exports
├── importer.py     # safe URL restores and mirror updates
├── layout.py       # activity-ID layout reconciliation
├── local_files.py  # atomic local copies and archived versions
├── wizard.py       # shared interactive import helpers
├── migration.py    # previous-layout migration
├── server.py       # local range-aware HTTP server
└── models.py       # shared value objects and errors
```

Run the checks with:

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q src tests
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) for project guidance.

## License and disclaimer

Released under the [MIT License](LICENSE). This independent community project is not affiliated with or endorsed by Ravin Academy or Moodle HQ.
