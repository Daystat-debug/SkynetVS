"""Run from restored Desktop 0.5 sources. Fixtures never contain runnable programs."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path.cwd()))
from modules.desktop_slots import Slots, inspect_archive
from modules.desktop_updates import Release, Refused, verify


class SlotPolicy(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.app = self.root / "app"
        self.archive = self.root / "package.zip"
        self.receipt = dict(version="Desktop Preview 0.5.1", tree="a"*40, profile_schema=1, install_protocol=1)

    def pack(self, extra=None):
        with ZipFile(self.archive, "w") as z:
            z.writestr("build/SkynetVS.exe", b"fixture")
            z.writestr("build/_internal/desktop-build.json", json.dumps(self.receipt))
            if extra:
                z.writestr(extra, b"")
        return Release("0.5.1", hashlib.sha256(self.archive.read_bytes()).hexdigest(),
                       self.archive.stat().st_size, 0, "a"*40)

    def test_schema_version_tree_checked_before_extraction(self):
        for field, invalid in (("profile_schema", 2), ("profile_schema", True), ("install_protocol", 2),
                               ("tree", "b"*40), ("version", "Desktop Preview 0.5.0")):
            with self.subTest(field=field, value=invalid), patch.dict(self.receipt, {field: invalid}):
                with self.assertRaises(Refused):
                    inspect_archive(self.archive, self.app, self.pack(), extract=True)
                self.assertFalse(self.app.exists())

    def test_reject_unsafe_and_ambiguous_paths_before_writes(self):
        for name in ("build/_internal/../outside", "other/_internal/x", "build/_internal/NUL",
                     "build/_internal/DESKTOP-build.json", "build/unexpected.exe"):
            with self.subTest(name=name), self.assertRaises(Refused):
                inspect_archive(self.archive, self.app, self.pack(name), extract=True)
            self.assertFalse(self.app.exists())

    def test_changed_file_and_added_file_quarantine(self):
        release = self.pack()
        inspect_archive(self.archive, self.app, release, extract=True)
        inspect_archive(self.archive, self.app, release, extract=False)
        extra = self.app / "_internal/extra"
        extra.touch()
        with self.assertRaises(Refused):
            inspect_archive(self.archive, self.app, release, extract=False)
        extra.unlink()
        (self.app / "SkynetVS.exe").write_bytes(b"changed")
        with self.assertRaises(Refused):
            inspect_archive(self.archive, self.app, release, extract=False)

    def test_short_slot_name_never_substitutes_for_full_signed_identity(self):
        raw = (Path(__file__).parent / "feeds/lab.json").read_bytes()
        release = verify(raw,"lab",installed=True)
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.root)}):
            slots = Slots(self.root/"dist/SkynetVS.exe", self.root/"profile","lab")
            folder = slots.root / release.digest[:20]
            folder.mkdir()
            (folder/"release.json").write_bytes(raw)
            other = release.digest[:20] + ("0" if release.digest[20] != "0" else "1") + release.digest[21:]
            with self.assertRaisesRegex(Refused, "идентичность"):
                slots.resolve(other)
            self.assertEqual(slots.state()["active"], "base")

    def test_lab_approval_cannot_authorize_preview_even_offline(self):
        raw = (Path(__file__).parent / "feeds/lab.json").read_bytes()
        with self.assertRaises(Refused):
            verify(raw, "preview", installed=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
