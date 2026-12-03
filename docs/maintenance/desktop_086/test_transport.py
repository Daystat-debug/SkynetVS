"""Small boundary checks in addition to the signed Windows slot cycle."""
import hashlib
from io import BytesIO
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

src = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0, str(src))
from modules import desktop_delta as delta, desktop_small_vosk as small


class FormatChecks(unittest.TestCase):
    def rebuild(self, records, check=lambda: None):
        payload = delta.MAGIC + records
        desired = b"cdXY"
        release = SimpleNamespace(size=len(desired), digest=hashlib.sha256(desired).hexdigest())
        with tempfile.TemporaryFile() as base:
            base.write(b"abcdef")
            base.flush()
            result = BytesIO()
            delta.reconstruct(base, BytesIO(payload), len(payload), result, release, None, check)
            return result.getvalue()

    def test_exact_copy_and_literal(self):
        self.assertEqual(self.rebuild(delta.RECORD.pack(1,2,2)+delta.RECORD.pack(0,0,2)+b"XY"), b"cdXY")

    def test_invalid_or_unbounded_operations(self):
        for op in ((1,6,2), (0,0,2**32-1), (2,0,1), (0,1,1), (1,0,0)):
            with self.subTest(op=op), self.assertRaises(ValueError):
                self.rebuild(delta.RECORD.pack(*op))

    def test_user_stop_before_read(self):
        def stop():
            raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.rebuild(b"", stop)

    def test_invalid_small_pack_never_published(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            package = root/"test.zip"
            with ZipFile(package, "w") as z:
                for name in small.FILES:
                    z.writestr(name, b"wrong")
            with patch.dict("os.environ", LOCALAPPDATA=d):
                with self.assertRaises(ValueError):
                    small.ensure([], lambda _: package)
                self.assertFalse(small.location().exists())
                self.assertEqual(list(small.location().parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()

