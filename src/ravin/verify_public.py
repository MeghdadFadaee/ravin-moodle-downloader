"""Read-only integrity checks for a public library and its recorded file metadata."""

from __future__ import annotations

import io
import json
import os
import posixpath
import shlex
import subprocess
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, TextIO
from urllib.parse import unquote, urlsplit

from .compare_public import _backup_target, _library_manifests, _objects
from .course_pdf import source_digest_bytes
from .models import MoodleError
from .scan import PORTABLE_MTIME_TOLERANCE_NS, _sha256


MAX_TEXT_BYTES = 1024 * 1024
REMOTE_PROBE_BATCH_SIZE = 256
Progress = Callable[[str, int, int], None]
FileProgress = Callable[[int], None]

ISSUE_LABELS = {
    "missing_file": "Missing files",
    "size_mismatch": "Size mismatches",
    "timestamp_mismatch": "Timestamp mismatches",
    "checksum_mismatch": "Checksum mismatches",
    "invalid_metadata": "Invalid metadata or links",
    "pdf_source_mismatch": "Course PDF source mismatches",
    "repair_failed": "Timestamp repairs that could not be completed",
    "file_repair_failed": "Files that could not be repaired",
}


class VerificationProgress:
    def __init__(self, stream: TextIO) -> None:
        self.stream = stream
        self.active = False
        self.last_update = 0.0

    def __call__(self, label: str, completed: int, total: int) -> None:
        if completed == 0:
            self.close()
        now = time.monotonic()
        if 0 < completed < total and now - self.last_update < 0.1:
            return
        line = label
        if total:
            width = 20
            filled = min(width, completed * width // total)
            bar = "#" * filled + "-" * (width - filled)
            line += f"  [{bar}]  {completed:,}/{total:,}  {completed * 100 // total}%"
        self.stream.write(f"\r{line}\x1b[K")
        self.stream.flush()
        self.active = True
        self.last_update = now
        if total and completed == total:
            self.close()

    def close(self) -> None:
        if self.active:
            self.stream.write("\n")
            self.stream.flush()
            self.active = False


def _object(value: Any, owner: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise MoodleError(f"expected a JSON object in {owner}")
    return value


@dataclass
class FileFacts:
    size: int
    mtime_ns: int
    sha256: str | None = None
    content: bytes | None = None


def _local_facts(
    root: Path, requests: dict[str, str], progress: FileProgress | None = None,
) -> dict[str, FileFacts]:
    facts = {}
    for index, (name, mode) in enumerate(requests.items(), 1):
        if progress and index > 1:
            progress(index - 1)
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            continue
        try:
            stat = path.stat()
            digest = _sha256(path) if mode == "hash" else None
            content = None
            if mode == "read" and stat.st_size <= MAX_TEXT_BYTES:
                with path.open("rb") as stream:
                    content = stream.read(MAX_TEXT_BYTES + 1)
        except OSError as exc:
            raise MoodleError(f"could not verify {name}: {exc}") from exc
        facts[name] = FileFacts(stat.st_size, stat.st_mtime_ns, digest, content)
    if progress:
        progress(len(requests))
    return facts


_REMOTE_PROBE = """
if stat -c '%s %Y' /dev/null >/dev/null 2>&1; then
    facts() { stat -c '%s %Y' "$1"; }
elif stat -f '%z %m' /dev/null >/dev/null 2>&1; then
    facts() { stat -f '%z %m' "$1"; }
else
    printf '%s\\n' 'No compatible stat command on the backup host.' >&2
    exit 1
fi
if type sha256sum >/dev/null 2>&1; then
    checksum() { sha256sum; }
elif type shasum >/dev/null 2>&1; then
    checksum() { shasum -a 256; }
elif type openssl >/dev/null 2>&1; then
    checksum() { openssl dgst -sha256 -r; }
else
    checksum() { printf '%s\\n' 'No SHA-256 command on the backup host.' >&2; return 1; }
fi
probe() {
    [ -f "$3" ] || return 0
    file_facts=$(facts "$3") || exit 1
    printf 'F %s %s\\n' "$1" "$file_facts"
    case "$2" in
        hash)
            digest=$(checksum < "$3") || exit 1
            printf 'H %s %s\\n' "$1" "${digest%% *}"
            ;;
        read)
            [ "${file_facts%% *}" -le 1048576 ] || return 0
            printf 'D %s %s\\n' "$1" "${file_facts%% *}"
            cat "$3" || exit 1
            printf '\\n'
            ;;
    esac
}
"""


def _remote_facts(
    host: str, root: str, requests: dict[str, str], progress: FileProgress | None = None,
) -> dict[str, FileFacts]:
    names = tuple(requests)
    facts: dict[str, FileFacts] = {}
    checked = 0

    def check_batch(batch: tuple[str, ...]) -> None:
        nonlocal checked
        try:
            facts.update(_remote_batch_facts(host, root, requests, batch))
        except MoodleError as exc:
            failure = exc.__cause__
            if (
                len(batch) < 2 or not isinstance(failure, subprocess.CalledProcessError)
                or (failure.returncode not in {-11, 139} and b"segmentation fault" not in (failure.stderr or b"").lower())
            ):
                raise
            midpoint = len(batch) // 2
            check_batch(batch[:midpoint])
            check_batch(batch[midpoint:])
            return
        checked += len(batch)
        if progress:
            progress(checked)

    for offset in range(0, len(names), REMOTE_PROBE_BATCH_SIZE):
        check_batch(names[offset:offset + REMOTE_PROBE_BATCH_SIZE])
    return facts


def _remote_batch_facts(
    host: str, root: str, requests: dict[str, str], names: tuple[str, ...],
) -> dict[str, FileFacts]:
    commands = [_REMOTE_PROBE]
    for index, name in enumerate(names):
        path = shlex.quote(str(PurePosixPath(root) / name))
        commands.append(f"probe {index} {requests[name]} {path}")
    commands.append("printf '%s\\n' ravin-verify-done")
    try:
        with io.BytesIO(_remote_script(host, commands)) as stream:
            facts: dict[str, FileFacts] = {}
            for line in stream:
                if line == b"ravin-verify-done\n":
                    return facts
                kind, index, value = line.split(maxsplit=2)
                name = names[int(index)]
                if kind == b"F":
                    size, mtime = map(int, value.split())
                    facts[name] = FileFacts(size, mtime * 1_000_000_000)
                elif kind == b"H":
                    facts[name].sha256 = value.strip().decode("ascii")
                elif kind == b"D":
                    size = int(value)
                    if not 0 <= size <= MAX_TEXT_BYTES:
                        raise ValueError("invalid metadata length")
                    facts[name].content = stream.read(size)
                    if len(facts[name].content) != size or stream.read(1) != b"\n":
                        raise ValueError("incomplete metadata response")
                else:
                    raise ValueError("unexpected response")
        raise ValueError("incomplete verification response")
    except (ValueError, IndexError, KeyError) as exc:
        raise MoodleError(f"invalid verification response from {host}: {exc}") from exc


def _ssh_command(host: str) -> list[str]:
    return ["ssh", "-C", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, "sh -s"]


def _remote_script(host: str, commands: list[str]) -> bytes:
    try:
        result = subprocess.run(
            _ssh_command(host),
            input=("\n".join(commands) + "\n").encode(), capture_output=True, check=True, timeout=180,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        stderr = getattr(exc, "stderr", None)
        detail = stderr.decode(errors="replace").strip() if isinstance(stderr, bytes) and stderr else str(exc)
        raise MoodleError(f"could not check or repair files on {host}: {detail}") from exc
    return result.stdout


_REMOTE_RESTORE = """
restore_time() {
    [ -f "$5" ] && [ ! -L "$5" ] || return 0
    before=$(facts "$5") || return 0
    [ "$before" = "$2 $3" ] || return 0
    # Older BusyBox versions only support setting both file times.
    TZ=UTC0 touch -c -m -t "$4" "$5" 2>/dev/null ||
        TZ=UTC0 touch -c -t "$4" "$5" || return 0
    after=$(facts "$5") || return 0
    [ "${after%% *}" = "$2" ] || return 0
    printf 'T %s %s\\n' "$1" "${after##* }"
}
"""


def _restore_remote_times(
    host: str, root: str, repairs: dict[str, tuple[FileFacts, int]],
) -> dict[str, int]:
    commands = [_REMOTE_PROBE, _REMOTE_RESTORE]
    names = list(repairs)
    for index, name in enumerate(names):
        previous, target_ns = repairs[name]
        date = datetime.fromtimestamp(target_ns // 1_000_000_000, timezone.utc).strftime("%Y%m%d%H%M.%S")
        path = shlex.quote(str(PurePosixPath(root) / name))
        commands.append(f"restore_time {index} {previous.size} {previous.mtime_ns // 1_000_000_000} {date} {path}")
    commands.append("printf '%s\\n' ravin-repair-done")
    response = _remote_script(host, commands).splitlines()
    if not response or response[-1] != b"ravin-repair-done":
        raise MoodleError(f"incomplete timestamp repair response from {host}")
    try:
        restored = {}
        for line in response[:-1]:
            kind, index, seconds = line.split()
            if kind != b"T":
                raise ValueError("unexpected repair response")
            restored[names[int(index)]] = int(seconds) * 1_000_000_000
    except (ValueError, IndexError) as exc:
        raise MoodleError(f"invalid timestamp repair response from {host}") from exc
    return restored


def _restore_local_times(root: Path, repairs: dict[str, tuple[FileFacts, int]]) -> dict[str, int]:
    restored = {}
    for name, (previous, target_ns) in repairs.items():
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            continue
        try:
            stat = path.stat()
            if not path.is_file() or (stat.st_size, stat.st_mtime_ns) != (previous.size, previous.mtime_ns):
                continue
            os.utime(path, ns=(stat.st_atime_ns, target_ns), follow_symlinks=False)
            restored[name] = path.stat().st_mtime_ns
        except OSError:
            continue
    return restored


class Verification:
    def __init__(self, target: str, progress: Progress | None) -> None:
        self.target = target
        self.ssh_target = _backup_target(target)
        self.root = Path(target).expanduser().resolve() if self.ssh_target is None else None
        self.requests: dict[str, str] = {}
        self.expected: dict[str, set[tuple[str, int | str]]] = defaultdict(set)
        self.facts: dict[str, FileFacts] = {}
        self.catalog: dict[int, dict[str, Any]] = {}
        self.courses: dict[int, dict[str, Any]] = {}
        self.pdf_checks: dict[str, tuple[dict[str, Any], list[tuple[str, str, str]]]] = {}
        self.examined: set[str] = set()
        self.issues: list[dict[str, Any]] = []
        self.progress = progress

    def issue(self, path: str, message: str, category: str = "invalid_metadata", **details: Any) -> None:
        self.issues.append({"path": path, "message": message, "category": category, **details})

    def add(self, name: str, mode: str = "stat", **values: Any) -> None:
        if mode != "stat" or name not in self.requests:
            self.requests[name] = mode
        for field, value in values.items():
            if value is None:
                continue
            if field == "sha256":
                if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdefABCDEF" for c in value):
                    self.issue(name, "invalid recorded SHA-256")
                    continue
                value = value.lower()
            elif type(value) is not int or (field == "size" and value < 0):
                self.issue(name, f"invalid recorded {field}")
                continue
            self.expected[name].add((field, value))

    def url(self, url: Any, course_id: int, owner: str) -> str | None:
        if isinstance(url, str):
            try:
                parsed = urlsplit(url)
            except ValueError:
                self.issue(owner, f"invalid relative file URL {url!r}")
                return None
            path = PurePosixPath(unquote(parsed.path))
            if (
                not (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment)
                and path.parts[:2] == ("courses", str(course_id)) and len(path.parts) > 2
                and ".." not in path.parts and not any(c in str(path) for c in "\0\r\n")
            ):
                return str(path)
        self.issue(owner, f"invalid relative file URL {url!r}")
        return None

    def probe(self, label: str) -> None:
        if not self.requests:
            return
        total = len(self.requests)
        callback = None
        if progress := self.progress:
            progress(label, 0, total)
            callback = lambda current: progress(label, current, total)
        self.examined.update(self.requests)
        if self.ssh_target:
            facts = _remote_facts(*self.ssh_target, self.requests, callback)
        else:
            assert self.root is not None
            facts = _local_facts(self.root, self.requests, callback)
        self.facts.update(facts)
        for name in self.requests.keys() - facts.keys():
            self.issue(name, "file is missing or is outside the library", "missing_file")
        self.requests.clear()

    def metadata(self, name: str) -> dict[str, Any] | None:
        facts = self.facts.get(name)
        if facts is None:
            return None
        if facts.content is None or len(facts.content) > MAX_TEXT_BYTES:
            self.issue(name, "metadata exceeds the verification size limit")
            return None
        try:
            metadata = json.loads(facts.content)
            if isinstance(metadata, dict):
                return metadata
        except ValueError:
            pass
        self.issue(name, "metadata is not a JSON object")
        return None

    def check_fields(self) -> None:
        for name, values in sorted(self.expected.items()):
            if name not in self.facts:
                continue
            for field, expected in sorted(values):
                actual = getattr(self.facts[name], field)
                if field == "mtime_ns" and abs(actual - expected) <= PORTABLE_MTIME_TOLERANCE_NS:
                    continue
                if actual != expected:
                    category = {"size": "size_mismatch", "mtime_ns": "timestamp_mismatch", "sha256": "checksum_mismatch"}
                    self.issue(name, f"{field} mismatch (recorded {expected}, found {actual})", category[field],
                               recorded=expected, actual=actual)

    def repair_timestamps(self) -> list[dict[str, Any]]:
        blocked = {issue["path"] for issue in self.issues}
        repairs = {}
        for name, values in sorted(self.expected.items()):
            actual = self.facts.get(name)
            times = {value for field, value in values if field == "mtime_ns"}
            if actual is None or name in blocked or not times or not any(field == "size" for field, _ in values):
                continue
            if any(getattr(actual, field) != value for field, value in values if field != "mtime_ns"):
                continue
            if all(abs(actual.mtime_ns - value) <= PORTABLE_MTIME_TOLERANCE_NS for value in times):
                continue
            target = max(times)
            precision_target = target // 1_000_000_000 * 1_000_000_000 if self.ssh_target else target
            if any(abs(precision_target - value) > PORTABLE_MTIME_TOLERANCE_NS for value in times):
                self.issue(name, "cannot repair conflicting recorded modification times", "repair_failed")
                continue
            repairs[name] = (actual, target)
        if not repairs:
            return []
        if self.progress:
            self.progress("Restoring recorded timestamps", 0, 0)
        if self.ssh_target:
            restored = _restore_remote_times(*self.ssh_target, repairs)
        else:
            assert self.root is not None
            restored = _restore_local_times(self.root, repairs)
        repaired = []
        for name, (actual, target) in repairs.items():
            observed = restored.get(name)
            if observed is None or abs(observed - target) > PORTABLE_MTIME_TOLERANCE_NS:
                self.issue(name, "could not restore the recorded modification time", "repair_failed")
                continue
            repaired.append({"path": name, "previous_mtime_ns": actual.mtime_ns, "mtime_ns": observed})
            actual.mtime_ns = observed
        return repaired


def _collect_course(
    verification: Verification, course_id: int, course: dict[str, Any], catalog_row: dict[str, Any],
    metadata_paths: set[str], pdf_checks: dict[str, tuple[dict[str, Any], list[tuple[str, str, str]]]],
) -> None:
    manifest = f"courses/{course_id}/manifest.json"
    if catalog_row.get("manifest_url", manifest) != manifest:
        verification.issue("courses/catalog.json", f"manifest URL does not match course {course_id}")
    summaries: dict[str, tuple[str, str, str]] = {}
    for section in _objects(course.get("sections"), f"sections in {manifest}"):
        chapter = section.get("title") or section.get("name") or ""
        for row in _objects(section.get("items"), f"items in {manifest}"):
            url = row.get("local_url")
            download_state = _object(row.get("state", {}), manifest).get("download")
            if url:
                if name := verification.url(url, course_id, manifest):
                    size = row.get("local_bytes", row.get("size"))
                    verification.add(name, size=size)
                    if download_state == "complete":
                        verification.add(name, size=row.get("remote_size"))
            elif download_state == "complete" or row.get("downloaded"):
                verification.issue(manifest, f"activity {row.get('activity_id')} has no downloaded file URL")
            for version in _objects(row.get("file_versions", []), f"file versions in {manifest}"):
                if name := verification.url(version.get("url"), course_id, manifest):
                    verification.add(name, size=version.get("size"), mtime_ns=version.get("mtime_ns"))
            for kind, artifact in _object(row.get("artifacts", {}), manifest).items():
                if name := verification.url(_object(artifact, manifest).get("url"), course_id, manifest):
                    metadata = kind in {"transcript_metadata", "summary_metadata"}
                    verification.add(name, "read" if metadata else "stat", size=artifact.get("size"))
                    if metadata:
                        metadata_paths.add(name)
                    elif kind == "summary":
                        summaries.setdefault(name, (chapter, row.get("title") or "", name))
    for pdf in (course.get("summary_pdf"), catalog_row.get("summary_pdf")):
        if pdf is not None and (name := verification.url(_object(pdf, manifest).get("url"), course_id, manifest)):
            verification.add(name, size=pdf.get("size"))
            sidecar = str(PurePosixPath(name).with_suffix(".meta.json"))
            verification.add(sidecar, "read")
            pdf_checks[sidecar] = (course, list(summaries.values()))


def inspect_public(target: str, progress: Progress | None = None) -> Verification:
    verification = Verification(target, progress)
    if progress:
        progress("Reading catalog and course manifests", 0, 0)
    problems: dict[str, str] = {}
    catalog, courses = _library_manifests(target, set(), problems=problems)
    verification.courses = courses
    verification.catalog = catalog
    for name, message in problems.items():
        verification.issue(name, message)
    metadata_paths: set[str] = set()
    pdf_checks: dict[str, tuple[dict[str, Any], list[tuple[str, str, str]]]] = {}
    for course_id, course in courses.items():
        try:
            _collect_course(verification, course_id, course, catalog[course_id], metadata_paths, pdf_checks)
        except MoodleError as exc:
            verification.issue(f"courses/{course_id}/manifest.json", str(exc))

    verification.probe("Checking manifest files")
    for name in sorted(metadata_paths):
        metadata = verification.metadata(name)
        if metadata is None:
            continue
        source = metadata.get("source")
        parent = PurePosixPath(name).parent
        if not isinstance(source, str) or any(c in source for c in "\0\r\n"):
            verification.issue(name, "missing or invalid source in metadata")
            continue
        path = PurePosixPath(posixpath.normpath(str(parent / source)))
        if not path.is_relative_to(parent.parent) or path == parent.parent:
            verification.issue(name, "metadata source is outside its activity")
            continue
        digest = metadata.get("source_sha256")
        verification.add(str(path), "hash" if digest is not None else "stat",
                         size=metadata.get("source_size"), mtime_ns=metadata.get("source_mtime_ns"), sha256=digest)
    pdf_metadata = {}
    for sidecar, (_, sources) in pdf_checks.items():
        metadata = verification.metadata(sidecar)
        if metadata is not None:
            pdf_metadata[sidecar] = metadata
            for _, _, path in sources:
                verification.add(path, "read")
    verification.probe("Checking sources and checksums")
    for sidecar, metadata in pdf_metadata.items():
        course, sources = pdf_checks[sidecar]
        content = []
        for chapter, title, path in sources:
            facts = verification.facts.get(path)
            if facts is None or facts.content is None or len(facts.content) > MAX_TEXT_BYTES:
                verification.issue(sidecar, f"cannot read summary source {path}", "pdf_source_mismatch")
                break
            try:
                nonempty = facts.content.decode("utf-8").strip()
            except UnicodeDecodeError:
                verification.issue(sidecar, f"summary source is not UTF-8: {path}", "pdf_source_mismatch")
                break
            if nonempty:
                content.append((chapter, title, facts.content))
        else:
            if metadata.get("summary_count") != len(content):
                verification.issue(sidecar, "recorded summary count does not match its sources", "pdf_source_mismatch")
            digest = source_digest_bytes(str(course.get("fullname", "")), content)
            if metadata.get("source_sha256") != digest:
                verification.issue(sidecar, "recorded summary source SHA-256 does not match", "pdf_source_mismatch")
    verification.pdf_checks = pdf_checks
    return verification


def verification_report(
    verification: Verification, *, timestamps: list[dict[str, Any]] | None = None,
    files_repaired: list[str] | None = None, pdfs_regenerated: list[str] | None = None,
) -> dict[str, Any]:
    unique = {(i["category"], i["path"], i["message"]): i for i in verification.issues}
    issues = [unique[key] for key in sorted(unique)]
    totals = Counter(issue["category"] for issue in issues)
    return {
        "target": verification.target, "courses_checked": len(verification.courses),
        "files_checked": len(verification.facts), "status": "needs_attention" if issues else "passed",
        "files_examined": len(verification.examined), "issue_count": len(issues),
        "issues_by_type": {category: totals[category] for category in ISSUE_LABELS if totals[category]},
        "timestamps_repaired": timestamps or [], "files_repaired": files_repaired or [],
        "pdfs_regenerated": pdfs_regenerated or [], "issues": issues,
    }


def verify_public(
    target: str, *, repair_timestamps: bool = False, progress: Progress | None = None,
) -> dict[str, Any]:
    verification = inspect_public(target, progress)
    timestamps = verification.repair_timestamps() if repair_timestamps else []
    verification.check_fields()
    return verification_report(verification, timestamps=timestamps)


def _format_issue(issue: dict[str, Any]) -> str:
    if issue["category"] == "timestamp_mismatch":
        try:
            recorded = datetime.fromtimestamp(issue["recorded"] / 1e9, timezone.utc)
            actual = datetime.fromtimestamp(issue["actual"] / 1e9, timezone.utc)
            return f"Recorded {recorded:%Y-%m-%d %H:%M:%S UTC}, found {actual:%Y-%m-%d %H:%M:%S UTC}"
        except (OverflowError, OSError, ValueError):
            pass
    if issue["category"] == "size_mismatch":
        return f'Recorded {issue["recorded"]:,} bytes, found {issue["actual"]:,} bytes'
    return issue["message"]


def format_verification(result: dict[str, Any]) -> str:
    title = "Needs attention" if result["issues"] else "Passed"
    lines = [f"Library verification  ·  {title}", f'Target  {result["target"]}', ""]
    metrics = [
        ("Courses", result["courses_checked"]),
        ("File references examined", result["files_examined"]),
        ("Files found", result["files_checked"]),
        ("Issues", result["issue_count"]),
    ]
    if result["timestamps_repaired"]:
        metrics.append(("Timestamps restored", len(result["timestamps_repaired"])))
    if result["files_repaired"]:
        metrics.append(("Files restored", len(result["files_repaired"])))
    if result["pdfs_regenerated"]:
        metrics.append(("Course PDFs rebuilt", len(result["pdfs_regenerated"])))
    lines.extend(f"  {label:<26}{value:>8,}" for label, value in metrics)
    if result["issues_by_type"]:
        lines.extend(("", "Issues by type"))
        lines.extend(
            f"  {ISSUE_LABELS[category]}  ·  {count:,}"
            for category, count in result["issues_by_type"].items()
        )
    grouped = defaultdict(list)
    for issue in result["issues"]:
        grouped[issue["category"]].append(issue)
    for category in result["issues_by_type"]:
        lines.extend(("", ISSUE_LABELS[category]))
        for issue in grouped[category]:
            lines.extend((f'  {issue["path"]}', f"    {_format_issue(issue)}"))
    return "\n".join(lines)
