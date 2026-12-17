"""Repair public library files using an explicitly trusted copy."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import uuid4

from .compare_public import _backup_target, _read_object
from .course_pdf import render_course_pdf
from .layout import manifest_lock
from .models import MoodleError
from .scan import PORTABLE_MTIME_TOLERANCE_NS, _sha256
from .verify_public import Progress, Verification, _ssh_command, inspect_public, verification_report


CATALOG = "courses/catalog.json"
COPY_ISSUES = {"missing_file", "size_mismatch", "checksum_mismatch", "invalid_metadata"}


def _safe_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.parts[:1] != ("courses",) or ".." in path.parts or any(char in name for char in "\0\r\n"):
        raise MoodleError(f"invalid library repair path {name!r}")
    return path


def _is_manifest(name: str) -> bool:
    parts = PurePosixPath(name).parts
    return len(parts) == 3 and parts[0] == "courses" and parts[1].isdigit() and parts[2] == "manifest.json"


class RepairLibrary:
    def __init__(self, target: str) -> None:
        self.remote = _backup_target(target)
        self.root = Path(target).expanduser().resolve() if self.remote is None else None

    def _local_path(self, relative: PurePosixPath) -> Path:
        assert self.root is not None
        path = self.root / relative
        if not path.resolve().is_relative_to(self.root) or path.is_symlink():
            raise MoodleError(f"repair path points outside the library or is a symlink: {relative}")
        return path

    def _remote_command(self, name: PurePosixPath, operation: str) -> list[str]:
        assert self.remote is not None
        host, root = self.remote
        lines = ["set -e", f"cd {shlex.quote(root)}"]
        # Never pass a path through a symlink when restoring a file.
        for path in reversed((name, *name.parents[:-1])):
            lines.append(f"[ ! -L {shlex.quote(str(path))} ]")
        return [*_ssh_command(host)[:-1], "\n".join([*lines, operation])]

    @staticmethod
    def _transfer(command: list[str], name: PurePosixPath, **streams) -> None:
        try:
            subprocess.run(command, stderr=subprocess.PIPE, check=True, **streams)
        except (OSError, subprocess.SubprocessError) as exc:
            detail = getattr(exc, "stderr", b"")
            message = detail.decode(errors="replace").strip() if detail else str(exc)
            raise MoodleError(f"could not transfer {name}: {message}") from exc

    def fetch(self, name: str, staged: Path) -> None:
        relative = _safe_path(name)
        staged.parent.mkdir(parents=True, exist_ok=True)
        if self.root is not None:
            shutil.copy2(self._local_path(relative), staged)
        else:
            quoted = shlex.quote(str(relative))
            command = self._remote_command(relative, f"[ -f {quoted} ]\ncat < {quoted}")
            with staged.open("wb") as stream:
                self._transfer(command, relative, stdout=stream, stdin=subprocess.DEVNULL)

    def publish(self, name: str, staged: Path) -> None:
        relative = _safe_path(name)
        if self.root is not None:
            path = self._local_path(relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(prefix=".ravin-repair-", dir=path.parent, delete=False) as handle:
                temporary = Path(handle.name)
            try:
                shutil.copy2(staged, temporary)
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
            return
        quoted = shlex.quote(str(relative))
        parent = shlex.quote(str(relative.parent))
        staged_name = shlex.quote(str(relative.parent / f".ravin-repair-{uuid4().hex}"))
        stat = staged.stat()
        date = datetime.fromtimestamp(stat.st_mtime, timezone.utc).strftime("%Y%m%d%H%M.%S")
        operation = "\n".join((
            f"mkdir -p {parent}",
            "[ ! -e " + quoted + " ] || [ -f " + quoted + " ]",
            f"trap {shlex.quote(f'rm -f -- {staged_name}')} 0",
            f"cat > {staged_name}",
            f'[ "$(wc -c < {staged_name})" -eq {stat.st_size} ]',
            f"TZ=UTC0 touch -m -t {date} {staged_name} 2>/dev/null || TZ=UTC0 touch -t {date} {staged_name}",
            f"mv -f {staged_name} {quoted}",
        ))
        command = self._remote_command(relative, operation)
        with staged.open("rb") as stream:
            self._transfer(command, relative, stdin=stream, stdout=subprocess.DEVNULL)


def _checked_copy(
    source: RepairLibrary, destination: RepairLibrary, name: str,
    staged: Path, expected: set[tuple[str, int | str]], actual_size: int | None,
) -> None:
    source.fetch(name, staged)
    stat = staged.stat()
    if (actual_size is not None and stat.st_size != actual_size) or any(
        field == "size" and stat.st_size != value for field, value in expected
    ):
        raise MoodleError("trusted copy does not match the recorded size")
    digests = {value for field, value in expected if field == "sha256"}
    if digests and digests != {_sha256(staged)}:
        raise MoodleError("trusted copy does not match the recorded checksum")
    times = {value for field, value in expected if field == "mtime_ns"}
    if times:
        if max(times) - min(times) > PORTABLE_MTIME_TOLERANCE_NS:
            raise MoodleError("recorded modification times disagree")
        os.utime(staged, ns=(stat.st_atime_ns, max(times)))
    destination.publish(name, staged)


def _inspect(target: str, progress: Progress | None) -> Verification:
    verification = inspect_public(target, progress)
    verification.check_fields()
    return verification


def _publish_pdf(
    library: RepairLibrary, workspace: Path, sidecar: str, verification: Verification,
) -> str:
    course, sources = verification.pdf_checks[sidecar]
    bad_sources = {issue["path"] for issue in verification.issues if issue["category"] in COPY_ISSUES}
    for _, _, path in sources:
        if path in bad_sources:
            raise MoodleError(f"cannot regenerate from an invalid summary: {path}")
        library.fetch(path, workspace / path)
    name = sidecar.removesuffix(".meta.json") + ".pdf"
    target = workspace / name
    count = render_course_pdf(workspace, course, target)

    course_id = course["id"]
    manifest_name = f"courses/{course_id}/manifest.json"
    manifest_file = workspace / manifest_name
    catalog_file = workspace / CATALOG
    library.fetch(manifest_name, manifest_file)
    library.fetch(CATALOG, catalog_file)
    manifest = _read_object(manifest_file)
    catalog = _read_object(catalog_file)
    pdf = (manifest["course"].get("summary_pdf") or verification.catalog[course_id]["summary_pdf"]).copy()
    pdf.update(summary_count=count, state="complete", size=target.stat().st_size)
    manifest["course"]["summary_pdf"] = pdf
    for row in catalog["courses"]:
        if int(row["id"]) == int(course_id):
            row["summary_pdf"] = pdf
            break
    for path, data in ((manifest_file, manifest), (catalog_file, catalog)):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for path in (name, sidecar, manifest_name, CATALOG):
        library.publish(path, workspace / path)
    return name


def repair_public(
    target: str, *, trusted: str | None = None, repair_pdfs: bool = False,
    repair_timestamps: bool = False, progress: Progress | None = None,
) -> dict:
    destination = RepairLibrary(target)
    source = RepairLibrary(trusted) if trusted else None
    if source and (source.remote, source.root) == (destination.remote, destination.root):
        raise MoodleError("the trusted source and repair target must be different libraries")

    files_repaired: list[str] = []
    pdfs_regenerated: list[str] = []
    failures: dict[str, str] = {}
    lock = manifest_lock(destination.root / "courses") if destination.root is not None else nullcontext()
    with lock, TemporaryDirectory(prefix="ravin-repair-") as directory:
        workspace = Path(directory)
        current = _inspect(target, progress)
        if source and trusted and current.issues:
            if progress:
                progress("Checking the trusted repair source", 0, 0)
            original = _inspect(trusted, progress)
            trusted_errors = {
                issue["path"] for issue in original.issues if issue["category"] != "timestamp_mismatch"
            }
            if any(issue["path"] == CATALOG for issue in current.issues):
                try:
                    document = workspace / CATALOG
                    if current.catalog:
                        # Keep valid target-only catalog entries when only a link is wrong.
                        destination.fetch(CATALOG, document)
                        catalog = _read_object(document)
                        for row in catalog["courses"]:
                            row["manifest_url"] = f"courses/{int(row['id'])}/manifest.json"
                        document.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    elif CATALOG not in trusted_errors:
                        source.fetch(CATALOG, document)
                    else:
                        raise MoodleError("the trusted catalog is invalid")
                    destination.publish(CATALOG, document)
                    files_repaired.append(CATALOG)
                    current = _inspect(target, progress)
                except (MoodleError, OSError) as exc:
                    failures[CATALOG] = str(exc)

            broken_manifests = {
                issue["path"] for issue in current.issues if issue["category"] == "invalid_metadata"
                and _is_manifest(issue["path"])
            }
            for name in sorted(broken_manifests):
                manifest_id = int(PurePosixPath(name).parent.name)
                if name in trusted_errors or manifest_id not in original.courses:
                    continue
                try:
                    document = workspace / name
                    source.fetch(name, document)
                    destination.publish(name, document)
                    files_repaired.append(name)
                except (MoodleError, OSError) as exc:
                    failures[name] = str(exc)
            if broken_manifests.intersection(files_repaired):
                current = _inspect(target, progress)

            pdf_paths = set(current.pdf_checks)
            pdf_paths.update(path.removesuffix(".meta.json") + ".pdf" for path in current.pdf_checks)
            candidates = {
                issue["path"] for issue in current.issues if issue["category"] in COPY_ISSUES
                and issue["path"] != CATALOG and not _is_manifest(issue["path"])
                and issue["path"] not in pdf_paths
            }
            for name in sorted(candidates):
                facts = original.facts.get(name)
                if facts is None or name in trusted_errors:
                    continue
                expected = current.expected.get(name, set()) | {
                    (field, value) for field, value in original.expected.get(name, set()) if field != "mtime_ns"
                }
                try:
                    _checked_copy(source, destination, name, workspace / name, expected, facts.size)
                    files_repaired.append(name)
                except (MoodleError, OSError) as exc:
                    failures[name] = str(exc)
            if candidates.intersection(files_repaired):
                current = _inspect(target, progress)
        if repair_pdfs:
            flagged = {issue["path"] for issue in current.issues}
            for sidecar in sorted(current.pdf_checks):
                pdf = sidecar.removesuffix(".meta.json") + ".pdf"
                if sidecar not in flagged and pdf not in flagged:
                    continue
                if progress:
                    progress("Regenerating course PDFs", 0, 0)
                try:
                    pdfs_regenerated.append(_publish_pdf(destination, workspace, sidecar, current))
                except (MoodleError, OSError, KeyError, ValueError) as exc:
                    failures[pdf] = str(exc)
            if pdfs_regenerated:
                current = _inspect(target, progress)
        timestamps = []
        if repair_timestamps:
            # Timestamp repair needs a fresh result without its own prior mismatch diagnostics.
            current.issues = [issue for issue in current.issues if issue["category"] != "timestamp_mismatch"]
            timestamps = current.repair_timestamps()
            current.check_fields()
    for name, message in failures.items():
        current.issue(name, message, "file_repair_failed")
    return verification_report(
        current, timestamps=timestamps, files_repaired=files_repaired, pdfs_regenerated=pdfs_regenerated,
    )
