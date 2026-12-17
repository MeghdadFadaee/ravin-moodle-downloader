from __future__ import annotations

import io
import json
import shlex
import shutil
import subprocess
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from ravin.cli import main
from ravin.models import FileItem


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def activity(activity_id: int, position: int = 1, **fields) -> dict:
    item = {
        "activity_id": activity_id,
        "activity_position": position,
        "activity_type": "resource",
        "title": f"Activity {activity_id}",
        "filename": "notes.pdf",
        "remote_size": 30,
        "state": {"download": "complete"},
    }
    return item | fields


def library(root: Path, courses: dict[int, list[dict]]) -> None:
    write_json(root / "courses/catalog.json", {"courses": [{"id": course_id} for course_id in courses]})
    for course_id, items in courses.items():
        write_json(root / f"courses/{course_id}/manifest.json", {"course": {
            "id": course_id, "fullname": f"Course {course_id}",
            "sections": [{"id": 8, "number": 0, "name": "First section", "items": items}],
        }})


class ComparePublicTests(unittest.TestCase):
    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.local = directory / "local public"
        self.backup = directory / "server public"
        self.stdout = stack.enter_context(redirect_stdout(io.StringIO()))
        self.stderr = stack.enter_context(redirect_stderr(io.StringIO()))

    def compare(self, *args: str, backup: str | None = None) -> int:
        return main([
            "compare-public", *args, "--public", str(self.local),
            "--backup", backup or str(self.backup), "--json",
        ])

    def test_suggests_only_pending_downloads_for_new_or_changed_activities(self) -> None:
        library(self.local, {44: [
            activity(10, 4), activity(12, remote_size=60, state={"download": "error"}),
            activity(14, state={"download": "partial"}),
            activity(15, state={"download": "complete", "transcript": "missing"}),
            activity(16, filename="", state={"download": "not_applicable"}),
            activity(17, 7, state={"download": "partial"}),
            activity(18, title="Renamed", state={"download": "partial"}),
        ]})
        library(self.backup, {44: [
            activity(10), activity(12), activity(13),
            activity(17, state={"download": "partial"}),
            activity(18, state={"download": "partial"}),
        ], 45: []})

        self.assertEqual(self.compare(), 0)
        report = json.loads(self.stdout.getvalue())
        first, second = report["courses"]
        self.assertEqual({row["id"]: row["status"] for row in first["activities"]}, {
            10: "moved", 12: "changed", 13: "backup-only", 14: "new", 15: "new",
            16: "new", 17: "moved", 18: "changed",
        })
        self.assertEqual(second["status"], "backup-only")
        self.assertEqual([shlex.split(step["command"]) for step in report["next"]], [
            ["ravin", "download", "44", "--activity", "12", "--activity", "14",
             "--skip-backed-up", str(self.backup), "--public", str(self.local)],
            ["ravin", "transcribe", "44", "--public", str(self.local)],
            ["ravin", "scan", "--public", str(self.local)],
        ])

    def test_sftp_fetches_only_catalog_and_selected_manifests(self) -> None:
        library(self.local, {44: [activity(10)]})
        library(self.backup, {44: [activity(10)], 45: []})
        transferred = []
        temp_roots = []

        def run(command, *, input, cwd, **kwargs):
            self.assertEqual(command, ["/usr/bin/sftp", "-C", "-b", "-", "backup-host"])
            self.assertEqual(input.splitlines()[0], 'cd "/storage/public library/"')
            temp_roots.append(cwd)
            for line in input.splitlines()[1:]:
                verb, source, destination = shlex.split(line)
                self.assertEqual(verb, "get")
                self.assertEqual(source, destination)
                transferred.append(source)
                shutil.copyfile(self.backup / source, cwd / destination)
            return subprocess.CompletedProcess(command, 0, "", "")

        with (
            patch("ravin.compare_public.subprocess.run", side_effect=run),
            patch("ravin.compare_public.shutil.which", return_value="/usr/bin/sftp"),
        ):
            self.assertEqual(self.compare("44", backup="backup-host:/storage/public library/"), 0)
        self.assertEqual(transferred, ["courses/catalog.json", "courses/44/manifest.json"])
        self.assertTrue(all(not root.exists() for root in temp_roots))
        self.assertEqual(json.loads(self.stdout.getvalue())["next"], [])

    def test_missing_manifest_fails_without_emitting_a_partial_report(self) -> None:
        library(self.local, {44: []})
        library(self.backup, {44: []})
        (self.backup / "courses/44/manifest.json").unlink()

        self.assertEqual(self.compare(), 1)
        self.assertEqual(self.stdout.getvalue(), "")
        self.assertIn("courses/44/manifest.json", self.stderr.getvalue())

    def test_suggests_only_files_without_matching_backup_paths(self) -> None:
        library(self.local, {44: [
            activity(10, state={"download": "missing"}),
            activity(11, state={"download": "missing"}),
            activity(12, remote_size=60, state={"download": "missing"}),
        ]})
        library(self.backup, {44: [
            activity(number, local_url=f"courses/44/content/{number}/notes.pdf", local_bytes=30)
            for number in (10, 11, 12)
        ]})
        for number in (10, 12):
            path = self.backup / f"courses/44/content/{number}/notes.pdf"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * 30)

        self.assertEqual(self.compare(), 0)
        report = json.loads(self.stdout.getvalue())
        self.assertEqual(report["courses"][0]["files_on_backup"], 1)
        self.assertEqual(shlex.split(report["next"][0]["command"])[:7], [
            "ravin", "download", "44", "--activity", "11", "--activity", "12",
        ])


class DownloadActivityTests(unittest.TestCase):
    def test_dry_run_reports_transfers_without_writing_the_library(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            redirect_stdout(io.StringIO()) as stdout,
            redirect_stderr(io.StringIO()),
            patch("ravin.cli._load_env_file"),
            patch("ravin.cli._authenticate") as authenticate,
            patch("ravin.cli._maybe_migrate") as migrate,
            patch("ravin.cli.scan_remote") as scan_remote,
            patch("ravin.cli.scan_offline") as scan_offline,
            patch("ravin.cli.update_download_state") as update,
        ):
            public = Path(directory) / "public"
            backup = Path(directory) / "backup"
            library(backup, {44: [
                activity(10, local_url="courses/44/content/notes.pdf", local_bytes=30),
            ]})
            saved = backup / "courses/44/content/notes.pdf"
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(b"x" * 30)

            old_bundle = public / "courses/44/content/001--001--11/files"
            old_bundle.mkdir(parents=True)
            (old_bundle / "local.pdf").write_bytes(b"x" * 30)
            partial_bundle = public / "courses/44/content/002--005--12/files"
            partial_bundle.mkdir(parents=True)
            (partial_bundle / "resume.pdf.part").write_bytes(b"x")
            before = list(public.rglob("*"))

            client = Mock()
            authenticate.return_value = client, "test"
            client.list_files.return_value = [
                FileItem(
                    44, "Section", "Activity", filename, "https://example.test",
                    filesize=30, section_number=2, activity_position=5, activity_id=number,
                )
                for number, filename in enumerate(("notes.pdf", "local.pdf", "resume.pdf", "new.pdf"), 10)
            ]
            self.assertEqual(main([
                "download", "44", "--dry-run", "--skip-backed-up", str(backup),
                "--public", str(public), "--json",
            ]), 0)
            report = json.loads(stdout.getvalue())
            self.assertEqual(report["skipped_backup"], 1)
            self.assertEqual(report["skipped_local"], 1)
            self.assertEqual(
                [(entry["activity_id"], entry["filename"], entry["action"]) for entry in report["would_download"]],
                [(12, "resume.pdf", "resume"), (13, "new.pdf", "download")],
            )
            for operation in (client.download, migrate, scan_remote, scan_offline, update):
                operation.assert_not_called()
            self.assertEqual(list(public.rglob("*")), before)

    def test_skips_only_the_verified_file_in_an_activity_with_multiple_files(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            redirect_stdout(io.StringIO()) as stdout,
            redirect_stderr(io.StringIO()) as stderr,
            patch("ravin.cli._load_env_file"),
            patch("ravin.cli._authenticate") as authenticate,
            patch("ravin.cli._maybe_migrate"),
            patch("ravin.cli.scan_remote"),
            patch("ravin.cli.scan_offline"),
            patch("ravin.cli.update_download_state"),
        ):
            public = Path(directory).resolve()
            backup = public / "backup"
            relative = "courses/44/content/notes%20here.pdf"
            library(backup, {44: [activity(10, local_url=relative, local_bytes=30)]})
            saved = backup / "courses/44/content/notes here.pdf"
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(b"x" * 30)
            client = Mock()
            authenticate.return_value = client, "test"
            client.list_files.return_value = [
                FileItem(44, "Section", "Activity", filename, "https://example.test", filesize=30, activity_id=10)
                for filename in ("notes.pdf", "new.pdf")
            ]
            client.download.return_value = public / "new.pdf"
            self.assertEqual(main([
                "download", "44", "--activity", "10", "--public", str(public),
                "--skip-backed-up", str(backup), "--json",
            ]), 0)
            self.assertEqual(client.download.call_args.args[0].filename, "new.pdf")
            self.assertEqual(client.download.call_count, 1)
            self.assertEqual(json.loads(stdout.getvalue()), [str(client.download.return_value)])
            self.assertIn("Skipped 1", stderr.getvalue())

    def test_activity_selection_limits_transfers_and_preserves_overwrite(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            redirect_stdout(io.StringIO()) as stdout,
            redirect_stderr(io.StringIO()),
            patch("ravin.cli._load_env_file"),
            patch("ravin.cli._authenticate") as authenticate,
            patch("ravin.cli._maybe_migrate"),
            patch("ravin.cli.scan_remote"),
            patch("ravin.cli.scan_offline"),
            patch("ravin.cli.update_download_state") as update,
        ):
            public = Path(directory).resolve()
            client = Mock()
            authenticate.return_value = client, "test"
            client.list_files.return_value = [
                FileItem(44, "Section", "Activity", f"{number}.pdf", "https://example.test", activity_id=number)
                for number in (10, 11, 12)
            ]
            client.download.return_value = public / "download.pdf"
            self.assertEqual(main([
                "download", "44", "--activity", "10", "--activity", "12", "--overwrite", "--json",
                "--public", str(public),
            ]), 0)
            self.assertEqual([call.args[0].activity_id for call in client.download.call_args_list], [10, 12])
            self.assertTrue(all(call.kwargs["overwrite"] for call in client.download.call_args_list))
            self.assertEqual(update.call_count, 2)
            self.assertEqual(json.loads(stdout.getvalue()), [str(client.download.return_value)] * 2)

            client.download.reset_mock()
            self.assertEqual(main([
                "download", "44", "--activity", "10", "--activity", "99", "--public", str(public),
            ]), 1)
            client.download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
