"""Run from the restored 0.4.0 sources using the build interpreter."""
import base64
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0,str(Path.cwd()))
from nacl.signing import SigningKey
from modules.desktop_updates import Client, Refused, LIMIT, numeric_version, verify


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.authority=SigningKey.generate()
        self.body=b"synthetic unsigned content"
        now=int(time.time())
        self.fields=dict(schema=1,product="SkynetVS-Desktop",channel="lab",status="accepted",
                         platform="windows-x64",format="onedir-zip",version="0.4.10",tree="1"*40,
                         size=len(self.body),sha256=hashlib.sha256(self.body).hexdigest(),
                         issued=now,expires=now+120)
        ctx=patch.dict("modules.desktop_updates.KEYS",{"lab":bytes(self.authority.verify_key).hex()})
        ctx.start()
        self.addCleanup(ctx.stop)

    def signed(self, **changes):
        payload=json.dumps(dict(self.fields,**changes)).encode()
        return json.dumps(dict(payload=base64.b64encode(payload).decode(),
                               signature=self.authority.sign(payload).signature.hex())).encode()

    def test_numeric_version_order_and_format(self):
        self.assertGreater(numeric_version("0.4.10"), numeric_version("0.4.2"))
        for version in ("0.4.01","0.4","0.4.1-rc",None):
            with self.subTest(version=version), self.assertRaises(Refused):
                verify(self.signed(version=version),"lab")

    def test_only_bounded_compatible_signed_commitments(self):
        for change in (dict(size=True),dict(size=LIMIT+1),dict(channel="preview"),
                       dict(product="other"),dict(format="exe"),dict(tree=""),dict(issued=int(time.time())+600)):
            with self.subTest(change=change), self.assertRaises(Refused):
                verify(self.signed(**change),"lab")
        raw=self.signed().replace(b'"payload":',b'"payload":"", "payload":')
        with self.assertRaises(Refused):
            verify(raw,"lab")

    def test_short_body_and_cancel_leave_no_visible_package(self):
        raw=self.signed()
        with tempfile.TemporaryDirectory() as work, patch.dict("os.environ",{"LOCALAPPDATA":work}):
            root=Path(work)
            for cancelled in (False, True):
                client=Client("lab",root/"profile",root/"install")
                @contextmanager
                def response(name,timeout):
                    if name=="release.json":
                        yield io.BytesIO(raw),len(raw)
                    else:
                        if cancelled:
                            client.stop()
                        yield io.BytesIO(self.body[:-1]),len(self.body)
                with patch.object(client,"response",side_effect=response), self.assertRaises(Refused):
                    client.download(verify(raw,"lab"))
                self.assertEqual(list((root/"SkynetVS-Updates/lab").iterdir()),[])

    def test_cache_refuses_overlap_with_profile(self):
        raw=self.signed()
        with tempfile.TemporaryDirectory() as work, patch.dict("os.environ",{"LOCALAPPDATA":work}):
            root=Path(work)
            c=Client("lab",root/"SkynetVS-Updates",root/"install")
            rel=verify(raw,"lab")
            with patch.object(c,"check",return_value=rel), self.assertRaises(Refused):
                c.download(rel)
            self.assertFalse(c.profile.exists())


if __name__=="__main__":
    unittest.main(verbosity=2)
