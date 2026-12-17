"""Command-line parser and application orchestration."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import argcomplete

from .auth import (
    _authenticate_browser_session,
    _browser_session_values,
    _credentials,
    _load_env_file,
    _save_env_values,
)
from .client import MoodleClient, download_destination, existing_download
from .compare_public import backed_up_downloads, compare_public, format_comparison
from .constants import DEFAULT_ENV_FILE, DEFAULT_RAVIN_LOGIN_URL, DEFAULT_SITE, ENV_KEYS, __version__
from .exporter import export_courses, format_export_result
from .importer import format_import_result, import_courses
from .layout import activity_bundle_directories
from .migration import migrate_library_to_public
from .models import FileItem, MoodleError
from .paths import _course_content_root
from .questions import format_questions_result, import_questions, questions_wizard
from .recordings import format_recording_result, import_recording, recording_wizard
from .scan import format_scan, scan_offline, scan_output, scan_remote, update_download_state
from .server import _serve_library
from .summarize import SummaryOptions, format_summary_result, summarize_courses
from .sync_public import sync_public
from .transcribe import TranscriptionOptions, format_transcription_result, transcribe_courses
from .verify_public import VerificationProgress, format_verification, verify_public


def _assessment_reference(value: str) -> int | str:
    return int(value) if value.isdigit() else value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scan and download your Ravin Academy Moodle courses.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--site", default=DEFAULT_SITE, help=f"Moodle base URL (default: {DEFAULT_SITE})")
    parser.add_argument(
        "--login-url",
        help=f"account portal used for browser login; defaults to {DEFAULT_RAVIN_LOGIN_URL} for Ravin Academy",
    )
    parser.add_argument("--username", help="LMS username; password is prompted securely")
    parser.add_argument("--web-only", action="store_true", help="skip the Moodle mobile API and use a web session")
    parser.add_argument("--browser-session", action="store_true", help="force browser-session authentication")
    parser.add_argument("--browser-user-agent", help="User-Agent copied from the logged-in browser")
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help=f"credentials and browser-session file (default: {DEFAULT_ENV_FILE})",
    )
    parser.add_argument("--refresh-session", action="store_true", help="refresh the saved browser session")
    parser.add_argument(
        "--manual-session",
        action="store_true",
        help="prompt for User-Agent and Cookie headers instead of opening a browser",
    )
    parser.add_argument(
        "--browser-profile",
        type=Path,
        default=Path.cwd() / ".ravin-browser-profile",
        help="persistent profile for automatic browser login",
    )
    parser.add_argument("--browser-executable", type=Path, help="installed browser executable")
    parser.add_argument("--login-timeout", type=int, default=600, help="interactive login timeout")
    subparsers = parser.add_subparsers(dest="command", required=True)

    completion_parser = subparsers.add_parser("completion", help="print shell tab-completion setup")
    completion_parser.add_argument("shell", choices=("bash", "zsh"), nargs="?", default="bash")
    completion_parser.add_argument("--install", action="store_true", help="save setup in your shell startup file")

    subparsers.add_parser("login", help="open a browser and refresh the saved LMS session")

    pdf_parser = subparsers.add_parser("pdf", help="create a course PDF from its local summaries")
    pdf_parser.add_argument("course_id", type=int)
    pdf_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    pdf_parser.add_argument("--json", action="store_true", help="print PDF details as JSON")

    scan_parser = subparsers.add_parser("scan", help="scan LMS courses and reconcile local learning state")
    scan_parser.add_argument("course_ids", nargs="*", type=int, help="optional course IDs; defaults to all courses")
    scan_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    scan_parser.add_argument("--offline", action="store_true", help="verify existing manifests without contacting LMS")
    scan_parser.add_argument("--json", action="store_true", help="print machine-readable scan results")

    download_parser = subparsers.add_parser("download", help="scan and download files from one course")
    download_parser.add_argument("course_id", type=int)
    download_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    download_parser.add_argument(
        "--activity", action="append", type=int, metavar="ID",
        help="download files from this Moodle activity only; repeat for more activities",
    )
    download_parser.add_argument("--overwrite", action="store_true")
    download_parser.add_argument(
        "--skip-backed-up", metavar="BACKUP",
        help="skip files with verified copies in a local or SSH backup library",
    )
    download_parser.add_argument(
        "-n", "--dry-run", action="store_true", help="show planned downloads without transferring course files",
    )
    download_parser.add_argument("--retries", type=int, default=5, help="retry interrupted files (default: 5)")
    download_parser.add_argument("--json", action="store_true", help="print downloaded paths as JSON")

    transcribe_parser = subparsers.add_parser(
        "transcribe",
        help="transcribe downloaded course media with Whisper",
    )
    transcribe_parser.add_argument(
        "course_ids", nargs="*", type=int, help="optional course IDs; defaults to all local courses"
    )
    transcribe_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    transcribe_parser.add_argument("--model", help="Whisper model; defaults to WHISPER_MODEL or large")
    transcribe_parser.add_argument(
        "--device", choices=("auto", "cpu", "cuda", "mps"), help="compute device; defaults to auto"
    )
    transcribe_parser.add_argument(
        "--language", help="Whisper language code; use 'auto' for detection (default: fa)"
    )
    transcribe_parser.add_argument(
        "--retries", type=int, default=2, help="additional attempts per failed file (default: 2)"
    )
    transcribe_parser.add_argument("--overwrite", action="store_true", help="replace matching transcripts")
    transcribe_parser.add_argument("--dry-run", action="store_true", help="show pending media without loading Whisper")
    transcribe_parser.add_argument(
        "--keep-awake",
        action=argparse.BooleanOptionalAction,
        default=sys.platform == "darwin",
        help="prevent macOS sleep while running (default: enabled on macOS)",
    )
    transcribe_parser.add_argument(
        "--validate-media",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="check for a readable audio stream with ffprobe (default: enabled)",
    )
    transcribe_parser.add_argument("--json", action="store_true", help="print the final result as JSON")

    summarize_parser = subparsers.add_parser(
        "summarize",
        help="generate Persian study summaries from transcripts with Codex CLI",
    )
    summarize_parser.add_argument(
        "course_ids", nargs="*", type=int, help="optional course IDs; defaults to all local courses"
    )
    summarize_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    summarize_parser.add_argument(
        "--model", help="Codex model override; defaults to CODEX_SUMMARY_MODEL or Codex configuration"
    )
    summarize_parser.add_argument(
        "--retries", type=int, default=2, help="additional attempts per failed transcript (default: 2)"
    )
    summarize_parser.add_argument(
        "--timeout", type=int, default=1800, help="maximum seconds for each Codex attempt (default: 1800)"
    )
    summarize_parser.add_argument("--overwrite", action="store_true", help="replace matching summaries")
    summarize_parser.add_argument("--dry-run", action="store_true", help="show pending transcripts without using Codex")
    summarize_parser.add_argument(
        "--keep-awake",
        action=argparse.BooleanOptionalAction,
        default=sys.platform == "darwin",
        help="prevent macOS sleep while running (default: enabled on macOS)",
    )
    summarize_parser.add_argument("--json", action="store_true", help="print the final result as JSON")

    questions_parser = subparsers.add_parser(
        "questions",
        help="interactively import or update questions for a local quiz",
        description="Import exam questions with a course-and-quiz wizard; all positional values are optional.",
    )
    questions_parser.add_argument("course_id", nargs="?", type=int, help="course containing the quiz")
    questions_parser.add_argument(
        "activity_id",
        nargs="?",
        type=_assessment_reference,
        help="Moodle quiz activity ID or local assessment ID",
    )
    questions_parser.add_argument("questions", nargs="?", type=Path, help="UTF-8 Markdown questions and answers")
    questions_parser.add_argument(
        "--file",
        dest="files",
        type=Path,
        action="append",
        default=[],
        help="optional original exam attachment; repeat for multiple files",
    )
    questions_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    questions_parser.add_argument("--json", action="store_true", help="print imported paths as JSON")

    final_exam_parser = subparsers.add_parser(
        "final-exam",
        help="import questions and attachments for a declared final exam",
        description=(
            "Import questions and optional attachments for the course assessment named final-exam; "
            "all positional values are optional."
        ),
    )
    final_exam_parser.add_argument("course_id", nargs="?", type=int, help="course containing the final exam")
    final_exam_parser.add_argument(
        "questions",
        nargs="?",
        type=Path,
        help="UTF-8 Markdown final-exam questions and answers",
    )
    final_exam_parser.add_argument(
        "--file",
        dest="files",
        type=Path,
        action="append",
        default=[],
        help="optional original exam attachment; repeat for multiple files",
    )
    final_exam_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    final_exam_parser.add_argument("--json", action="store_true", help="print imported paths as JSON")

    recording_parser = subparsers.add_parser(
        "recording",
        aliases=["recordings"],
        help="interactively add a local recording to a live class",
        description="Add a video recording with a course-and-live-class wizard; all values are optional.",
    )
    recording_parser.add_argument("course_id", nargs="?", type=int, help="course containing the live class")
    recording_parser.add_argument("activity_id", nargs="?", type=int, help="Moodle live-class activity ID")
    recording_parser.add_argument("video", nargs="?", type=Path, help="local video recording")
    recording_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    recording_parser.add_argument("--json", action="store_true", help="print imported paths as JSON")

    export_parser = subparsers.add_parser(
        "export",
        help="create a ZIP archive of all local course data",
        description="Export public/courses as a portable ZIP; videos are excluded unless explicitly included.",
    )
    export_parser.add_argument(
        "--output",
        type=Path,
        help="destination ZIP path (default: PUBLIC/exports/YYYY-MM-DD_HH-MM-SS.zip)",
    )
    export_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    export_parser.add_argument(
        "--include-videos",
        action="store_true",
        help="include current and archived video files (can make the ZIP very large)",
    )
    export_parser.add_argument("--json", action="store_true", help="print export details as JSON")

    import_parser = subparsers.add_parser(
        "import",
        help="restore or update local courses from an export URL",
        description="Download a Ravin course ZIP, merge it over local courses, and run an offline scan.",
    )
    import_parser.add_argument("url", help="direct http:// or https:// URL to a Ravin export ZIP")
    import_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    import_parser.add_argument(
        "--timeout",
        type=int,
        default=60,
        help="network read timeout in seconds (default: 60)",
    )
    import_parser.add_argument("--json", action="store_true", help="print import and scan details as JSON")

    sync_parser = subparsers.add_parser(
        "sync-public",
        help="sync the public library to an SSH destination without videos",
        description="Sync public course data with rsync while excluding current and partial video files.",
    )
    sync_parser.add_argument(
        "-d",
        "--destination",
        help="rsync SSH destination (USER@HOST:PATH); defaults to SYNC_PUBLIC_DESTINATION",
    )
    sync_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    sync_parser.add_argument("-n", "--dry-run", action="store_true", help="show changes without transferring files")
    sync_parser.add_argument(
        "--delete",
        action="store_true",
        help="delete remote non-video files that are missing locally",
    )

    compare_parser = subparsers.add_parser(
        "compare-public",
        help="compare two libraries using only their catalogs and course manifests",
    )
    compare_parser.add_argument("course_ids", nargs="*", type=int, metavar="COURSE_ID", help="compare only these courses")
    compare_parser.add_argument(
        "-d", "--backup", "--destination",
        help="local backup directory or SSH destination (USER@HOST:/path); defaults to SYNC_PUBLIC_DESTINATION",
    )
    compare_parser.add_argument("--public", type=Path, default=Path("public"), help="local public web root")
    compare_parser.add_argument("--json", action="store_true", help="print differences and next commands as JSON")
    compare_parser.add_argument(
        "--manifest-only", action="store_true", help="compare saved metadata alone without checking backup files",
    )

    verify_parser = subparsers.add_parser("verify-public", help="check a public library against its recorded file metadata")
    verify_parser.add_argument("target", nargs="?", default="public", help="local library or SSH destination (USER@HOST:/path)")
    verify_parser.add_argument("--json", action="store_true", help="print the verification report as JSON")
    verify_parser.add_argument(
        "--repair-timestamps", action="store_true", help="restore recorded modification times after verifying file metadata",
    )
    verify_parser.add_argument(
        "--repair-from", metavar="LIBRARY", help="repair from a trusted local or SSH copy of the same library",
    )
    verify_parser.add_argument(
        "--repair-pdfs", action="store_true", help="regenerate missing or stale course PDFs from the target's summaries",
    )

    serve_parser = subparsers.add_parser("serve", help="serve the public learning library locally")
    serve_parser.add_argument("--public", type=Path, default=Path("public"), help="public web root")
    serve_parser.add_argument("--host", default="127.0.0.1", help="local bind address")
    serve_parser.add_argument("--port", type=int, default=8765, help="local port")
    serve_parser.add_argument("--open", action="store_true", help="open the library in your default browser")
    return parser


def _maybe_migrate(public: Path) -> None:
    if any((public / "courses").glob("*/manifest.json")):
        return
    legacy = Path("library").resolve()
    if (legacy / "courses.json").is_file():
        print("Migrating the previous library layout...", file=sys.stderr)
        migrate_library_to_public(legacy, public)


def _authenticate(args: argparse.Namespace) -> tuple[MoodleClient, str]:
    args.env_values = _load_env_file(args.env_file)
    persist = not getattr(args, "dry_run", False)
    saved_session = _browser_session_values(args, fresh=args.refresh_session)
    if args.browser_session or args.refresh_session or saved_session is not None:
        return _authenticate_browser_session(args, saved_session, persist=persist)
    username, password = _credentials(args)
    if persist:
        _save_env_values(args.env_file, {ENV_KEYS["username"]: username, ENV_KEYS["password"]: password})
    args.env_values.update({ENV_KEYS["username"]: username, ENV_KEYS["password"]: password})
    client = MoodleClient(args.site, username, password, web_only=args.web_only)
    try:
        mode = client.authenticate()
    except MoodleError as exc:
        if "cloudflare requires a real browser session" not in str(exc).casefold():
            raise
        print("Cloudflare blocked password login; opening the authentication browser.", file=sys.stderr)
        return _authenticate_browser_session(args, persist=persist)
    return client, mode


def _show_download_preview(
    public: Path, course_id: int, files: list[FileItem], backed_up: set[FileItem], *, overwrite: bool, as_json: bool,
) -> None:
    bundles = activity_bundle_directories(_course_content_root(public, course_id))
    planned = []
    skipped_local = 0
    for item in files:
        destination = download_destination(item, public)
        previous = tuple(
            bundle / "files" for bundle in bundles.get(item.activity_id or 0, [])
            if bundle != destination.parent.parent
        )
        if not overwrite and existing_download(item, destination, previous) is not None:
            skipped_local += 1
            continue
        partial_bytes = 0
        if not overwrite:
            for directory in (destination.parent, *previous):
                partial = directory / (destination.name + ".part")
                if partial.is_file():
                    partial_bytes = partial.stat().st_size
                    break
        planned.append({
            "activity_id": item.activity_id,
            "activity": item.activity,
            "filename": item.filename,
            "size_bytes": item.filesize,
            "action": "resume" if partial_bytes else "download",
        })
    if as_json:
        print(json.dumps({
            "would_download": planned,
            "skipped_local": skipped_local,
            "skipped_backup": len(backed_up),
        }, ensure_ascii=False, indent=2))
        return
    print(f"Dry run for course {course_id}")
    print(f"Would download or resume {len(planned)} files. Skipping {len(backed_up)} on the backup "
          f"and {skipped_local} already present locally.")
    for entry in planned:
        activity_id = entry["activity_id"] or "no ID"
        size = f'{entry["size_bytes"]:,} bytes' if entry["size_bytes"] is not None else "size unknown"
        print(f'  {entry["action"]} [{activity_id}] {entry["filename"]} ({size})')


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    argcomplete.autocomplete(parser)
    args = parser.parse_args(argv)
    if args.command == "completion":
        if args.install:
            from .completion import install_completion
            try:
                startup = install_completion(args.shell)
            except (OSError, ValueError) as exc:
                print(f"Could not install completion: {exc}", file=sys.stderr)
                return 1
            print(f"Installed {args.shell} completion in {startup}. Open a new shell to enable it.")
            return 0
        print(argcomplete.shellcode(["ravin"], shell=args.shell))
        return 0
    try:
        if args.command == "pdf":
            from .course_pdf import create_course_pdf
            result = create_course_pdf(args.public, args.course_id)
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else
                  f"Created PDF from {result['summary_count']} summaries: {result['path']}")
            return 0

        if args.command == "serve":
            _serve_library(args.public, args.host, args.port, args.open)
            return 0

        if args.command == "sync-public":
            return sync_public(
                args.public,
                args.destination,
                dry_run=args.dry_run,
                delete=args.delete,
            )

        if args.command == "compare-public":
            backup = args.backup or os.getenv("SYNC_PUBLIC_DESTINATION")
            if not backup:
                raise MoodleError("provide --backup or set SYNC_PUBLIC_DESTINATION")
            ravin = ("ravin",) if args.site == DEFAULT_SITE else ("ravin", "--site", args.site)
            result = compare_public(
                args.public, backup, args.course_ids, ravin=ravin, manifest_only=args.manifest_only,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else format_comparison(result))
            return 0

        if args.command == "verify-public":
            progress = VerificationProgress(sys.stderr) if sys.stderr.isatty() else None
            try:
                if args.repair_from or args.repair_pdfs:
                    from .repair_public import repair_public
                    result = repair_public(
                        args.target, trusted=args.repair_from, progress=progress,
                        repair_pdfs=bool(args.repair_from or args.repair_pdfs),
                        repair_timestamps=bool(args.repair_from or args.repair_timestamps),
                    )
                else:
                    result = verify_public(args.target, repair_timestamps=args.repair_timestamps, progress=progress)
            finally:
                if progress:
                    progress.close()
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else format_verification(result))
            return int(bool(result["issues"]))

        public = getattr(args, "public", Path("public")).expanduser().resolve()
        if not getattr(args, "dry_run", False) and args.command in {
            "scan", "download", "transcribe", "summarize", "questions", "final-exam", "recording",
            "recordings", "export", "import",
        }:
            _maybe_migrate(public)

        if args.command == "export":
            result = export_courses(
                public,
                args.output,
                include_videos=args.include_videos,
                progress=None if args.json else lambda message: print(message, file=sys.stderr),
            )
            print(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2)
                if args.json else format_export_result(result)
            )
            return 0

        if args.command == "import":
            result, catalog = import_courses(
                public,
                args.url,
                timeout=args.timeout,
                progress=None if args.json else lambda message: print(message, file=sys.stderr),
            )
            if args.json:
                print(json.dumps(
                    {"import": result.to_dict(), "scan": scan_output(catalog)},
                    ensure_ascii=False,
                    indent=2,
                ))
            else:
                print(format_import_result(result))
                print()
                print(format_scan(catalog))
            return 0

        if args.command == "scan" and args.offline:
            catalog = scan_offline(public, args.course_ids)
            print(json.dumps(scan_output(catalog), ensure_ascii=False, indent=2) if args.json else format_scan(catalog))
            return 0

        if args.command == "transcribe":
            env_values = _load_env_file(args.env_file)
            model = args.model or env_values.get("WHISPER_MODEL") or os.getenv("WHISPER_MODEL") or "large"
            device = args.device or env_values.get("WHISPER_DEVICE") or os.getenv("WHISPER_DEVICE") or "auto"
            language_value = (
                args.language
                if args.language is not None
                else env_values.get("WHISPER_LANGUAGE", os.getenv("WHISPER_LANGUAGE", "fa"))
            )
            language = None if not language_value or language_value.casefold() == "auto" else language_value
            result = transcribe_courses(
                TranscriptionOptions(
                    public=public,
                    course_ids=tuple(args.course_ids),
                    model=model,
                    device=device,
                    language=language,
                    retries=args.retries,
                    overwrite=args.overwrite,
                    dry_run=args.dry_run,
                    keep_awake=args.keep_awake,
                    validate_media=args.validate_media,
                )
            )
            print(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2)
                if args.json else format_transcription_result(result)
            )
            return result.exit_code

        if args.command == "summarize":
            env_values = _load_env_file(args.env_file)
            model = args.model or env_values.get("CODEX_SUMMARY_MODEL") or os.getenv("CODEX_SUMMARY_MODEL")
            result = summarize_courses(
                SummaryOptions(
                    public=public,
                    course_ids=tuple(args.course_ids),
                    model=model,
                    retries=args.retries,
                    timeout=args.timeout,
                    overwrite=args.overwrite,
                    dry_run=args.dry_run,
                    keep_awake=args.keep_awake,
                )
            )
            print(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2)
                if args.json else format_summary_result(result)
            )
            return result.exit_code

        if args.command in {"questions", "final-exam"}:
            activity_id = "final-exam" if args.command == "final-exam" else args.activity_id
            interactive = args.course_id is None or activity_id is None or args.questions is None
            course_id, activity_id, questions_path, attachment_paths = questions_wizard(
                public,
                args.course_id,
                activity_id,
                args.questions,
                tuple(args.files),
                prompt_for_attachment=interactive,
            ) if interactive else (
                args.course_id,
                activity_id,
                args.questions,
                tuple(args.files),
            )
            result = import_questions(
                public,
                course_id,
                activity_id,
                questions_path,
                attachment_paths,
            )
            print(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2)
                if args.json else format_questions_result(result)
            )
            return 0

        if args.command in {"recording", "recordings"}:
            course_id, activity_id, recording_path = recording_wizard(
                public,
                args.course_id,
                args.activity_id,
                args.video,
            )
            result = import_recording(public, course_id, activity_id, recording_path)
            print(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2)
                if args.json else format_recording_result(result)
            )
            return 0

        args.env_values = _load_env_file(args.env_file)
        if args.command == "login":
            _client, mode = _authenticate_browser_session(args)
            print(f"Authenticated using {mode}; updated {args.env_file}.")
            return 0

        client, mode = _authenticate(args)
        print(f"Authenticated using {mode}.", file=sys.stderr)

        if args.command == "scan":
            catalog = scan_remote(client, public, args.course_ids)
            print(json.dumps(scan_output(catalog), ensure_ascii=False, indent=2) if args.json else format_scan(catalog))
            return 0

        if not args.dry_run:
            scan_remote(client, public, [args.course_id])
        files = client.list_files(args.course_id)
        if args.activity:
            selected = set(args.activity)
            files = [item for item in files if item.activity_id in selected]
            missing = selected - {item.activity_id for item in files}
            if missing:
                ids = ", ".join(map(str, sorted(missing)))
                raise MoodleError(f"no downloadable files for activity ID(s) {ids} in course {args.course_id}")
        backed_up = set()
        if args.skip_backed_up and files:
            backed_up = backed_up_downloads(args.skip_backed_up, args.course_id, files)
            files = [item for item in files if item not in backed_up]
        if args.dry_run:
            _show_download_preview(
                public, args.course_id, files, backed_up, overwrite=args.overwrite, as_json=args.json,
            )
            return 0
        if args.skip_backed_up:
            print(f"Skipped {len(backed_up)} LMS file entries with copies on the backup.", file=sys.stderr)
        if not files:
            message = "All selected files are on the backup." if backed_up else "No downloadable files were found."
            print("[]" if args.json and backed_up else message)
            return 0
        downloaded: list[str] = []
        for number, item in enumerate(files, 1):
            print(f"[{number}/{len(files)}] {item.activity}: {item.filename}", file=sys.stderr)
            path = client.download(
                item,
                public,
                overwrite=args.overwrite,
                retries=max(args.retries, 0),
            )
            update_download_state(public, item, path)
            downloaded.append(str(path))
        catalog = scan_offline(public, [args.course_id])
        if args.json:
            print(json.dumps(downloaded, ensure_ascii=False, indent=2))
        else:
            print(f"Checked {len(downloaded)} LMS file entries in {public / 'courses' / str(args.course_id)}")
            print()
            print(format_scan(catalog))
        return 0
    except (MoodleError, KeyboardInterrupt) as exc:
        if isinstance(exc, KeyboardInterrupt):
            print("\nCancelled.", file=sys.stderr)
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1
