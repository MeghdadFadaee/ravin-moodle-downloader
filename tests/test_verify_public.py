from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from ravin.cli import main
from ravin.course_pdf import source_digest_bytes
from ravin.repair_public import RepairLibrary


class VerifyPublicTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.course_dir = self.root / "courses/44"
        self.artifacts = self.course_dir / "content/001--001--20/artifacts"
        self.artifacts.mkdir(parents=True)
        self.video = self.artifacts.parent / "files" / "class's video.mp4"
        self.video.parent.mkdir()
        self.video.write_bytes(b"synthetic-video")
        self.transcript = self.artifacts / "transcript.fa.txt"
        self.transcript.write_bytes(b"synthetic transcript")
        summary = self.artifacts / "summary.fa.md"
        summary.write_bytes(b"synthetic summary")
        video_stat = self.video.stat()
        transcript_stat = self.transcript.stat()
        video_meta = self.artifacts / "transcript.meta.json"
        self.write(video_meta, {
            "source": f"../files/{self.video.name}", "source_size": video_stat.st_size,
            "source_mtime_ns": video_stat.st_mtime_ns,
        })
        summary_meta = self.artifacts / "summary.meta.json"
        self.write(summary_meta, {
            "source": self.transcript.name, "source_size": transcript_stat.st_size,
            "source_mtime_ns": transcript_stat.st_mtime_ns,
            "source_sha256": hashlib.sha256(self.transcript.read_bytes()).hexdigest(),
        })
        pdf = self.course_dir / "summaries.fa.pdf"
        pdf.write_bytes(b"synthetic pdf")
        self.write(pdf.with_suffix(".meta.json"), {
            "summary_count": 1,
            "source_sha256": source_digest_bytes("Synthetic", [("Chapter", "Class", summary.read_bytes())]),
        })
        self.course = {
            "id": 44, "fullname": "Synthetic", "summary_pdf": self.record(pdf),
            "sections": [{"name": "Chapter", "items": [{
                "activity_id": 20, "title": "Class", "state": {"download": "complete"},
                "local_url": self.record(self.video)["url"], "local_bytes": video_stat.st_size,
                "file_versions": [self.record(self.video) | {"mtime_ns": video_stat.st_mtime_ns}],
                "artifacts": {
                    "transcript": self.record(self.transcript), "transcript_metadata": self.record(video_meta),
                    "summary": self.record(summary), "summary_metadata": self.record(summary_meta),
                },
            }]}],
        }
        self.catalog = {44: {"id": 44, "manifest_url": "courses/44/manifest.json"}}
        self.write(self.course_dir / "manifest.json", {"course": self.course})
        self.write(self.root / "courses/catalog.json", {"courses": list(self.catalog.values())})

    def record(self, path: Path) -> dict:
        return {"url": quote(path.relative_to(self.root).as_posix()), "size": path.stat().st_size}

    @staticmethod
    def write(path: Path, value: dict) -> None:
        path.write_text(json.dumps(value), encoding="utf-8")

    def verify(self, target: str, *args: str) -> tuple[int, dict]:
        with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()):
            status = main(["verify-public", target, "--json", *args])
        return status, json.loads(stdout.getvalue())

    def test_valid_local_library_including_artifact_sources(self) -> None:
        status, report = self.verify(str(self.root))
        self.assertEqual(status, 0)
        self.assertEqual(report["files_checked"], 7)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["issue_count"], 0)
        self.assertEqual(report["issues"], [])

    def test_reports_truncated_missing_and_same_size_modified_files(self) -> None:
        self.video.write_bytes(b"x")
        self.transcript.write_bytes(b"x" * self.transcript.stat().st_size)
        (self.course_dir / "summaries.fa.pdf").unlink()
        status, report = self.verify(str(self.root))
        self.assertEqual(status, 1)
        self.assertEqual(report["status"], "needs_attention")
        self.assertEqual(report["issues_by_type"]["missing_file"], 1)
        self.assertEqual(report["issues_by_type"]["size_mismatch"], 1)
        self.assertEqual(report["issues_by_type"]["checksum_mismatch"], 1)
        messages = [row["message"] for row in report["issues"]]
        self.assertTrue(any("size mismatch" in message for message in messages))
        self.assertTrue(any("sha256 mismatch" in message for message in messages))
        self.assertTrue(any("file is missing" in message for message in messages))

    def test_repairs_timestamp_only_for_a_file_that_passes_content_checks(self) -> None:
        original_video = self.video.stat()
        original_transcript = self.transcript.stat()
        shifted_video_time = original_video.st_mtime_ns - 86_400_000_000_000
        shifted_transcript_time = original_transcript.st_mtime_ns - 86_400_000_000_000
        os.utime(self.video, ns=(original_video.st_atime_ns, shifted_video_time))
        self.transcript.write_bytes(b"x" * original_transcript.st_size)
        os.utime(self.transcript, ns=(original_transcript.st_atime_ns, shifted_transcript_time))
        with_time_error, _ = self.verify(str(self.root))
        self.assertEqual(with_time_error, 1)
        self.assertEqual(self.video.stat().st_mtime_ns, shifted_video_time)
        previous_video_content = self.video.read_bytes()

        status, report = self.verify(str(self.root), "--repair-timestamps")
        self.assertEqual(status, 1)
        self.assertEqual(len(report["timestamps_repaired"]), 1)
        self.assertEqual(report["timestamps_repaired"][0]["previous_mtime_ns"], shifted_video_time)
        self.assertEqual(self.video.stat().st_mtime_ns, original_video.st_mtime_ns)
        self.assertEqual(self.video.read_bytes(), previous_video_content)
        self.assertEqual(self.transcript.stat().st_mtime_ns, shifted_transcript_time)
        self.assertTrue(any("sha256 mismatch" in row["message"] for row in report["issues"]))

    def test_ssh_reads_metadata_and_probes_paths_without_streaming_media(self) -> None:
        real_run = subprocess.run
        scripts = []

        def remote_run(command, **kwargs):
            self.assertEqual(command[-2:], ["example-backup", "sh -s"])
            scripts.append(kwargs["input"])
            return real_run(["sh", "-s"], **kwargs)

        with (
            patch("ravin.verify_public._library_manifests", return_value=(self.catalog, {44: self.course})),
            patch("ravin.verify_public.subprocess.run", side_effect=remote_run),
        ):
            status, report = self.verify(f"example-backup:{self.root}")
        self.assertEqual(status, 0, report["issues"])
        self.assertEqual(report["files_checked"], 7)
        self.assertEqual(len(scripts), 2)
        self.assertIn(b"probe 0 stat", scripts[0])
        self.assertNotIn(b"synthetic-video", b"".join(scripts))

    def test_interactive_ssh_progress_is_written_to_stderr_with_json(self) -> None:
        class Terminal(io.StringIO):
            def isatty(self) -> bool:
                return True

        real_run = subprocess.run

        def remote_run(command, **kwargs):
            self.assertEqual(command[-2:], ["example-backup", "sh -s"])
            return real_run(["sh", "-s"], **kwargs)

        with (
            patch("ravin.verify_public._library_manifests", return_value=(self.catalog, {44: self.course})),
            patch("ravin.verify_public.subprocess.run", side_effect=remote_run),
            redirect_stdout(io.StringIO()) as stdout,
            redirect_stderr(Terminal()) as stderr,
        ):
            status = main(["verify-public", f"example-backup:{self.root}", "--json"])
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(stdout.getvalue())["status"], "passed")
        progress = stderr.getvalue()
        self.assertIn("Reading catalog and course manifests", progress)
        self.assertIn("Checking manifest files  [####################]  7/7", progress)
        self.assertIn("Checking sources and checksums  [####################]  3/3", progress)

    def test_remote_probe_retries_smaller_batches_after_a_crash(self) -> None:
        real_run = subprocess.run
        batches = []

        def remote_run(command, **kwargs):
            batch = sum(line.startswith(b"probe ") for line in kwargs["input"].splitlines())
            batches.append(batch)
            if batch > 2:
                raise subprocess.CalledProcessError(1, command, stderr=b"Segmentation fault")
            return real_run(["sh", "-s"], **kwargs)

        with (
            patch("ravin.verify_public._library_manifests", return_value=(self.catalog, {44: self.course})),
            patch("ravin.verify_public.REMOTE_PROBE_BATCH_SIZE", 4),
            patch("ravin.verify_public.subprocess.run", side_effect=remote_run),
        ):
            status, report = self.verify(f"example-backup:{self.root}")
        self.assertEqual(status, 0)
        self.assertEqual(report["files_checked"], 7)
        self.assertEqual(batches, [4, 2, 2, 3, 1, 2, 3, 1, 2])

    def test_remote_timestamp_repair_runs_where_the_file_is_stored(self) -> None:
        original = self.video.stat()
        os.utime(self.video, ns=(original.st_atime_ns, original.st_mtime_ns - 60_000_000_000))
        real_run = subprocess.run

        def remote_run(command, **kwargs):
            self.assertEqual(command[-2:], ["example-backup", "sh -s"])
            return real_run(["sh", "-s"], **kwargs)

        with (
            patch("ravin.verify_public._library_manifests", return_value=(self.catalog, {44: self.course})),
            patch("ravin.verify_public.subprocess.run", side_effect=remote_run),
        ):
            status, report = self.verify(f"example-backup:{self.root}", "--repair-timestamps")
        self.assertEqual(status, 0, report["issues"])
        self.assertEqual(len(report["timestamps_repaired"]), 1)
        self.assertEqual(int(self.video.stat().st_mtime), int(original.st_mtime))

    def test_repairs_missing_corrupt_and_malformed_files_from_a_trusted_library(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            trusted = Path(directory) / "backup"
            shutil.copytree(self.root, trusted)
            self.video.unlink()
            self.transcript.write_bytes(b"x" * self.transcript.stat().st_size)
            transcript_metadata = self.artifacts / "transcript.meta.json"
            transcript_metadata.write_text("{", encoding="utf-8")
            status, report = self.verify(str(self.root), "--repair-from", str(trusted))
            self.assertEqual(status, 0, report["issues"])
            self.assertEqual(set(report["files_repaired"]), {
                path.relative_to(self.root).as_posix()
                for path in (self.video, self.transcript, transcript_metadata)
            })
            self.assertEqual(self.video.read_bytes(), b"synthetic-video")
            self.assertEqual(self.transcript.read_bytes(), b"synthetic transcript")

    def test_recovers_an_unreadable_catalog_and_course_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            trusted = Path(directory) / "backup"
            shutil.copytree(self.root, trusted)
            (self.root / "courses/catalog.json").write_text("{", encoding="utf-8")
            (self.course_dir / "manifest.json").unlink()
            status, report = self.verify(str(self.root), "--repair-from", str(trusted))
            self.assertEqual(status, 0, report["issues"])
            self.assertEqual(report["files_repaired"], ["courses/catalog.json", "courses/44/manifest.json"])

    def test_refuses_a_trusted_file_that_disagrees_with_target_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            trusted = Path(directory) / "backup"
            shutil.copytree(self.root, trusted)
            original = self.transcript.read_bytes()
            other = b"x" * len(original)
            (trusted / self.transcript.relative_to(self.root)).write_bytes(other)
            sidecar = trusted / self.artifacts.relative_to(self.root) / "summary.meta.json"
            self.write(sidecar, {
                "source": self.transcript.name, "source_size": len(other),
                "source_sha256": hashlib.sha256(other).hexdigest(),
            })
            manifest = trusted / "courses/44/manifest.json"
            course = json.loads(manifest.read_text())
            course["course"]["sections"][0]["items"][0]["artifacts"]["summary_metadata"]["size"] = sidecar.stat().st_size
            self.write(manifest, course)
            self.transcript.unlink()
            status, report = self.verify(str(self.root), "--repair-from", str(trusted))
            self.assertEqual(status, 1)
            self.assertFalse(self.transcript.exists())
            self.assertTrue(any("trusted copy does not match" in item["message"] for item in report["issues"]))

    def test_regenerates_pdf_from_the_targets_summaries(self) -> None:
        pdf = self.course_dir / "summaries.fa.pdf"
        changed_summary = b"updated summary!"
        (self.artifacts / "summary.fa.md").write_bytes(changed_summary)
        manifest_path = self.course_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["course"]["sections"][0]["items"][0]["artifacts"]["summary"]["size"] = len(changed_summary)
        self.write(manifest_path, manifest)

        def fake_renderer(root, course, target):
            staged = root / (self.artifacts / "summary.fa.md").relative_to(self.root)
            self.assertEqual(staged.read_bytes(), changed_summary)
            target.write_bytes(b"rebuilt synthetic pdf")
            self.write(target.with_suffix(".meta.json"), {
                "summary_count": 1,
                "source_sha256": source_digest_bytes(course["fullname"], [("Chapter", "Class", changed_summary)]),
            })
            return 1

        with patch("ravin.repair_public.render_course_pdf", side_effect=fake_renderer):
            status, report = self.verify(str(self.root), "--repair-pdfs")
        self.assertEqual(status, 0, report["issues"])
        self.assertEqual(report["pdfs_regenerated"], ["courses/44/summaries.fa.pdf"])
        self.assertEqual(pdf.read_bytes(), b"rebuilt synthetic pdf")

    def test_ssh_transfer_stages_then_replaces_a_file_with_a_quoted_name(self) -> None:
        real_run = subprocess.run
        remote = RepairLibrary(f"example-backup:{self.root}")
        source = self.root / "payload"
        source.write_bytes(b"fixed\x00media")
        copied = self.root / "copy"
        relative = self.video.relative_to(self.root).as_posix()

        def remote_run(command, **kwargs):
            self.assertEqual(command[-2], "example-backup")
            return real_run(["sh", "-c", command[-1]], **kwargs)

        with patch("ravin.repair_public.subprocess.run", side_effect=remote_run):
            remote.publish(relative, source)
            remote.fetch(relative, copied)
        self.assertEqual(copied.read_bytes(), source.read_bytes())
        self.assertEqual(list(self.video.parent.glob(".ravin-repair-*")), [])
