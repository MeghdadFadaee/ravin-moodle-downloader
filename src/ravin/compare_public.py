"""Compare the catalogs and course manifests of two public libraries."""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any, Iterable
from urllib.parse import unquote, urlsplit

from .constants import LIVE_CLASS_MODULES
from .models import FileItem, MoodleError


INCOMPLETE_STATES = {"missing", "partial", "stale", "error"}
BackupFile = tuple[int, int, str, int | None]


def _read_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MoodleError(f"could not read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise MoodleError(f"expected a JSON object in {path}")
    return value


def _objects(value: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise MoodleError(f"expected a list of objects for {label}")
    return value


def _positive_id(value: Any) -> int | None:
    if isinstance(value, (int, str)) and str(value).isascii() and str(value).isdecimal():
        number = int(value)
        return number if number > 0 else None
    return None


def _catalog_entries(root: Path) -> dict[int, dict[str, Any]]:
    path = root / "courses" / "catalog.json"
    courses = _objects(_read_object(path).get("courses"), f"courses in {path}")
    entries = {}
    for course in courses:
        course_id = _positive_id(course.get("id"))
        if course_id is None or course_id in entries:
            raise MoodleError(f"invalid or duplicate course ID in {path}")
        entries[course_id] = course
    return entries


def _catalog_ids(root: Path) -> set[int]:
    return set(_catalog_entries(root))


def _manifest(root: Path, course_id: int) -> dict[str, Any]:
    path = root / "courses" / str(course_id) / "manifest.json"
    course = _read_object(path).get("course")
    if not isinstance(course, dict) or _positive_id(course.get("id")) != course_id:
        raise MoodleError(f"expected course {course_id} in {path}")
    return course


def _sftp_get(
    executable: str, host: str, remote: str, root: Path, paths: list[str], *, allow_missing: bool = False,
) -> None:
    # Batch syntax is interpreted by sftp, with no remote shell involved.
    if any(character in remote for character in "\r\n\0"):
        raise MoodleError("invalid newline or NUL in the SSH backup directory")
    quoted_remote = remote.replace("\\", "\\\\").replace('"', '\\"')
    commands = [f'cd "{quoted_remote}"']
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        commands.append(f"{'-' if allow_missing else ''}get {path} {path}")
    try:
        result = subprocess.run(
            [executable, "-C", "-b", "-", host], input="\n".join(commands) + "\n",
            cwd=root, text=True, capture_output=True, check=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip() or exc.stdout.strip() or f"exit status {exc.returncode}"
        raise MoodleError(f"could not copy backup manifests from {host} via SFTP: {detail}") from exc
    except OSError as exc:
        raise MoodleError(f"could not run sftp: {exc}") from exc


def _backup_target(backup: str) -> tuple[str, str] | None:
    target = re.fullmatch(r"([^/:]+):(/.*)", backup, flags=re.DOTALL)
    if not target:
        return None
    host, remote = target.groups()
    if not re.fullmatch(r"(?:[a-zA-Z0-9_][a-zA-Z0-9_.-]*@)?[a-zA-Z0-9][a-zA-Z0-9_.-]*", host):
        raise MoodleError("use an SSH host alias or USER@HOST in the backup destination")
    return host, remote


def _library_manifests(
    backup: str, selected: set[int], *, problems: dict[str, str] | None = None,
) -> tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]]:
    def catalog_from(root: Path) -> dict[int, dict[str, Any]]:
        try:
            return _catalog_entries(root)
        except MoodleError as exc:
            if problems is None:
                raise
            problems["courses/catalog.json"] = str(exc)
            return {}

    def courses_from(root: Path, ids: set[int]) -> dict[int, dict[str, Any]]:
        courses = {}
        for course_id in sorted(selected & ids if selected else ids):
            try:
                courses[course_id] = _manifest(root, course_id)
            except MoodleError as exc:
                if problems is None:
                    raise
                problems[f"courses/{course_id}/manifest.json"] = str(exc)
        return courses

    target = _backup_target(backup)
    if not target:
        root = Path(backup).expanduser().resolve()
        catalog = catalog_from(root)
        return catalog, courses_from(root, set(catalog))

    host, remote = target
    executable = shutil.which("sftp")
    if executable is None:
        raise MoodleError("sftp is not installed locally; you can also compare a local backup directory")
    with TemporaryDirectory(prefix="ravin-compare-") as directory:
        root = Path(directory)
        options = {"allow_missing": True} if problems is not None else {}
        _sftp_get(executable, host, remote, root, ["courses/catalog.json"], **options)
        catalog = catalog_from(root)
        ids = set(catalog)
        requested = sorted(selected & ids if selected else ids)
        if requested:
            paths = [f"courses/{course_id}/manifest.json" for course_id in requested]
            _sftp_get(executable, host, remote, root, paths, **options)
        return catalog, courses_from(root, ids)


def _backup_courses(backup: str, selected: set[int]) -> tuple[set[int], dict[int, dict[str, Any]]]:
    catalog, courses = _library_manifests(backup, selected)
    return set(catalog), courses


def _activities(course: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    activities: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for section in _objects(course.get("sections"), f"sections in course {course['id']}"):
        for item in _objects(section.get("items"), f"activities in course {course['id']}"):
            activity_id = _positive_id(item.get("activity_id"))
            if activity_id:
                key = f"activity:{activity_id}"
            elif item.get("id"):
                key = f"record:{item['id']}"
            else:
                raise MoodleError(f"activity without a stable ID in course {course['id']}")
            activities[key].append({
                **item,
                "section_id": item.get("section_id") or section.get("id"),
                "section_number": section.get("number", item.get("section_number")),
                "section_title": section.get("name"),
            })
    return activities


def _state(item: dict[str, Any], category: str) -> str | None:
    state = item.get("state") or {}
    if category in state:
        return state[category]
    if category == "download" and item.get("filename"):
        return "complete" if item.get("downloaded") or item.get("status") == "downloaded" else "missing"
    return None


def _changes(current: list[dict[str, Any]], previous: list[dict[str, Any]]) -> list[str]:
    comparisons = (
        ("moved", lambda item: (item.get("section_id"), item.get("section_number"), item.get("activity_position"))),
        ("details", lambda item: (
            item.get("title"), item.get("description") or "", item.get("activity_type"),
        )),
        ("files", lambda item: (item.get("filename") or "", item.get("remote_size"))),
        ("recorded state", lambda item: (
            item.get("filename") or "", item.get("local_bytes") or 0,
            *(_state(item, category) for category in ("download", "transcript", "summary", "questions")),
        )),
    )
    return [
        label for label, fields in comparisons
        if sorted(map(fields, current), key=repr) != sorted(map(fields, previous), key=repr)
    ]


def _needs_download(item: dict[str, Any]) -> bool:
    activity_type = item.get("activity_type") or ""
    return (
        bool(item.get("filename"))
        and activity_type not in LIVE_CLASS_MODULES | {"quiz", "localexam"}
        and _state(item, "download") in INCOMPLETE_STATES
    )


def _existing_backup_paths(backup: str, paths: set[PurePosixPath]) -> set[PurePosixPath]:
    if not paths:
        return set()
    target = _backup_target(backup)
    if not target:
        root = Path(backup).expanduser().resolve()
        return {path for path in paths if (root / path).is_file()}

    host, remote = target
    ordered = sorted(paths)
    commands = []
    for index, path in enumerate(ordered):
        absolute_path = shlex.quote(str(PurePosixPath(remote) / path))
        commands.append(f"[ -f {absolute_path} ] && printf '%s\\n' ravin-file:{index}")
    commands.append("printf '%s\\n' ravin-done")
    try:
        result = subprocess.run(
            ["ssh", "-C", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, "sh -s"],
            input="\n".join(commands) + "\n", text=True, capture_output=True, check=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        detail = getattr(exc, "stderr", None) or str(exc)
        raise MoodleError(f"could not verify backup files on {host}: {detail.strip()}") from exc
    lines = set(result.stdout.splitlines())
    if "ravin-done" not in lines:
        raise MoodleError(f"incomplete response while verifying backup files on {host}")
    return {path for index, path in enumerate(ordered) if f"ravin-file:{index}" in lines}


def _verified_backup_files(
    backup: str,
    activities: dict[int, dict[str, list[dict[str, Any]]]],
    candidates: Iterable[BackupFile],
) -> set[BackupFile]:
    matches: dict[BackupFile, set[PurePosixPath]] = defaultdict(set)
    for candidate in candidates:
        course_id, activity_id, filename, size = candidate
        for item in activities.get(course_id, {}).get(f"activity:{activity_id}", []):
            if item.get("filename") != filename or _state(item, "download") != "complete":
                continue
            recorded_size = item.get("local_bytes", item.get("remote_size"))
            if size is not None and size != recorded_size:
                continue
            url = urlsplit(item.get("local_url") or "")
            path = PurePosixPath(unquote(url.path))
            if (
                not url.scheme and not url.netloc and "\0" not in str(path)
                and path.parts[:2] == ("courses", str(course_id)) and ".." not in path.parts
            ):
                matches[candidate].add(path)
    present = _existing_backup_paths(backup, {path for paths in matches.values() for path in paths})
    return {candidate for candidate, paths in matches.items() if not paths.isdisjoint(present)}


def backed_up_downloads(backup: str, course_id: int, files: list[FileItem]) -> set[FileItem]:
    _, courses = _backup_courses(backup, {course_id})
    if course_id not in courses:
        return set()
    keys: dict[FileItem, BackupFile] = {
        item: (course_id, item.activity_id, item.filename, item.filesize)
        for item in files if item.activity_id is not None
    }
    verified = _verified_backup_files(backup, {course_id: _activities(courses[course_id])}, keys.values())
    return {item for item, key in keys.items() if key in verified}


def compare_public(
    public: Path, backup: str, course_ids: list[int], *,
    ravin: tuple[str, ...] = ("ravin",), manifest_only: bool = False,
) -> dict[str, Any]:
    public_root = public.expanduser().resolve()
    selected = set(course_ids)
    if not (public_root / "courses" / "catalog.json").is_file():
        raise MoodleError(f"no catalog in {public_root}; run ravin scan for this library first")
    local_ids = _catalog_ids(public_root)
    backup_ids, backup_courses = _backup_courses(backup, selected)
    available = local_ids | backup_ids
    if missing := selected - available:
        raise MoodleError(f"course ID(s) missing from both catalogs: {', '.join(map(str, sorted(missing)))}")

    local_courses = {
        course_id: _manifest(public_root, course_id)
        for course_id in sorted(local_ids & (selected or available))
    }
    local_items = {course_id: _activities(course) for course_id, course in local_courses.items()}
    backup_items = {course_id: _activities(course) for course_id, course in backup_courses.items()}
    candidates = (
        (course_id, activity_id, item["filename"], item.get("remote_size"))
        for course_id, activities in local_items.items()
        for items in activities.values()
        for item in items
        if _needs_download(item) and (activity_id := _positive_id(item.get("activity_id"))) is not None
    )
    verified = set() if manifest_only else _verified_backup_files(backup, backup_items, candidates)
    public_args = ["--public", str(public_root)] if public != Path("public") else []
    results = []
    suggestions = []
    refresh_catalog = False
    for course_id in sorted(selected or available):
        local = local_courses.get(course_id)
        previous = backup_courses.get(course_id)
        current_activities = local_items.get(course_id, {})
        backup_activities = backup_items.get(course_id, {})
        activities = []
        downloads: set[int] = set()
        backup_count = 0
        untargeted = False
        transcribe = summarize = False
        for key in sorted(current_activities.keys() | backup_activities.keys()):
            current = current_activities.get(key, [])
            before = backup_activities.get(key, [])
            changes = _changes(current, before) if current and before else []
            if current and before and not changes:
                continue
            record = (current or before)[0]
            activity_id = _positive_id(record.get("activity_id"))
            pending = [item for item in current if _needs_download(item)]
            restorable = sum(
                (course_id, activity_id, item["filename"], item.get("remote_size")) in verified
                for item in pending
            )
            backup_count += restorable
            activities.append({
                "key": key,
                "id": activity_id,
                "title": record.get("title") or record.get("filename") or key,
                "status": ("backup-only" if not current else "new" if not before else
                           "moved" if changes == ["moved"] else "changed"),
                "changes": changes,
                "local_section": current[0].get("section_title") if current else None,
                "backup_section": before[0].get("section_title") if before else None,
                "files_on_backup": restorable,
            })
            if before and not {"files", "recorded state"}.intersection(changes):
                continue
            if len(pending) > restorable:
                if activity_id is None:
                    untargeted = True
                else:
                    downloads.add(activity_id)
            for item in current:
                if _state(item, "download") != "complete":
                    continue
                transcript_state = _state(item, "transcript")
                transcribe |= transcript_state in INCOMPLETE_STATES
                summarize |= transcript_state == "complete" and _state(item, "summary") in INCOMPLETE_STATES

        status = "backup-only" if local is None else "new" if previous is None else "shared"
        course = local or previous or {}
        results.append({
            "id": course_id, "title": course.get("fullname") or str(course_id),
            "status": status, "activities": activities, "files_on_backup": backup_count,
        })
        if downloads or untargeted:
            arguments = ["download", str(course_id)]
            if not untargeted:
                for activity_id in sorted(downloads):
                    arguments.extend(("--activity", str(activity_id)))
            if not manifest_only:
                arguments.extend(("--skip-backed-up", backup))
            suggestions.append({
                "command": shlex.join([*ravin, *arguments, *public_args]),
                "reason": "Download or resume files marked incomplete in the local manifest."
                          if manifest_only else "Download incomplete files without a verified backup copy.",
            })
        if transcribe:
            suggestions.append({
                "command": shlex.join([*ravin, "transcribe", str(course_id), *public_args]),
                "reason": "Create or refresh transcripts for downloaded media.",
            })
        if summarize:
            suggestions.append({
                "command": shlex.join([*ravin, "summarize", str(course_id), *public_args]),
                "reason": "Create or refresh summaries for available transcripts.",
            })
        refresh_catalog |= status == "backup-only"

    if refresh_catalog:
        suggestions.append({
            "command": shlex.join([*ravin, "scan", *public_args]),
            "reason": "Refresh the local Moodle catalog for courses found only on the backup.",
        })
    return {"courses": results, "next": suggestions}


def format_comparison(result: dict[str, Any]) -> str:
    lines = []
    for course in result["courses"]:
        heading = f'{course["id"]}  {course["title"]}'
        if course["status"] != "shared":
            heading += f' [{course["status"]}]'
        lines.append(heading)
        if course["files_on_backup"]:
            lines.append(f'  {course["files_on_backup"]} locally incomplete files are available on the backup.')
        for activity in course["activities"]:
            changes = f' ({", ".join(activity["changes"])})' if activity["changes"] else ""
            copied = f' [{activity["files_on_backup"]} on backup]' if activity["files_on_backup"] else ""
            lines.append(
                f'  {activity["status"]}: {activity["title"]} [{activity["id"] or activity["key"]}]{changes}{copied}'
            )
        if not course["activities"] and course["status"] == "shared":
            lines.append("  No activity differences recorded.")

    if not lines:
        lines.append("Both catalogs are empty.")
    lines.append("")
    lines.append("Next")
    for step in result["next"]:
        lines.extend((f'  {step["command"]}', f'    {step["reason"]}'))
    if not result["next"]:
        lines.append("  No local work suggested by this comparison.")
    return "\n".join(lines)
