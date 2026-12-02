"""Run from either restored 0.6 source tree. No installer or working profiles used."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0,str(Path.cwd()))
from modules.desktop_release import CHANNEL
from modules.desktop_installation import packages
from modules.desktop_slots import inspect_archive
from modules.desktop_updates import Release, Refused, Client, verify


class InstallerPolicy(unittest.TestCase):
    def test_receipt_requires_passive_protocol_and_exact_channel(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            archive=root/"package.zip"
            tree="b"*40
            for lane,protocol,accepted in ((CHANNEL,2,True),(CHANNEL,1,False),
                    ("lab" if CHANNEL=="preview" else "preview",2,False),(CHANNEL,True,False)):
                receipt=dict(version="Desktop Preview 0.6.1",tree=tree,channel=lane,
                             profile_schema=1,install_protocol=protocol)
                dest=root/(lane+str(protocol))
                with ZipFile(archive,"w") as z:
                    z.writestr("build/SkynetVS.exe",b"inert bytes")
                    z.writestr("build/_internal/desktop-build.json",json.dumps(receipt))
                rel=Release("0.6.1",hashlib.sha256(archive.read_bytes()).hexdigest(),archive.stat().st_size,0,tree)
                if accepted:
                    inspect_archive(archive,dest,rel,extract=True)
                    inspect_archive(archive,dest,rel,extract=False)
                else:
                    with self.assertRaises(Refused):
                        inspect_archive(archive,dest,rel,extract=True)
                    self.assertFalse(dest.exists())

    def test_other_channel_and_lab_signature(self):
        raw=(Path(__file__).parent/"feeds/lab.json").read_bytes()
        with self.assertRaises(Refused):
            verify(raw,"preview",installed=True)
        self.assertEqual(verify(raw,"lab",installed=True).version,"0.6.1")
        with self.assertRaises(Refused):
            Client("lab" if CHANNEL=="preview" else "preview", Path.cwd(),Path.cwd())

    def test_foreign_store_is_not_adopted(self):
        with tempfile.TemporaryDirectory() as name,patch.dict(os.environ,{"LOCALAPPDATA":name}):
            root=Path(name)/"SkynetVS-Packages"/CHANNEL
            root.mkdir(parents=True)
            data=root/"foreign"
            data.write_bytes(b"keep")
            with self.assertRaises(ValueError):
                packages()
            with self.assertRaises(ValueError):
                packages(create=False)
            self.assertEqual([p.name for p in root.iterdir()],["foreign"])
            self.assertEqual(data.read_bytes(),b"keep")


if __name__=="__main__":
    unittest.main(verbosity=2)
