"""Exercise an independent signed model revision with a throwaway in-memory test authority."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

from nacl.signing import SigningKey


def run(src, report):
    sys.path.insert(0,str(src.resolve()))
    from modules import desktop_vosk_store as packs
    from modules.desktop_vosk import LargeDecoder
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        os.environ["LOCALAPPDATA"] = temp
        assert LargeDecoder(threading.Event(),16000).state == "absent"
        rows.append("absent_small")
        source = Path(temp)/"input"
        key = SigningKey.generate()
        def issue(tag):
            files = {}
            for rel in packs.FILES:
                path = source/rel
                path.parent.mkdir(parents=True,exist_ok=True)
                data = (tag+rel).encode()
                path.write_bytes(data)
                files[rel] = [len(data), hashlib.sha256(data).hexdigest()]
            raw = json.dumps(files).encode()
            sig = key.sign(b"SkynetVS/Lab/Vosk/v1\0"+raw).signature.hex()
            manifest = Path(temp)/("release-"+tag+".json")
            manifest.write_text(json.dumps(dict(payload=base64.b64encode(raw).decode(),signature=sig)))
            return manifest
        one = issue("one")
        try:
            packs.install(source,one)
        except Exception as error:
            assert type(error).__name__ == "BadSignatureError"
            rows.append("foreign_signature_rejected")
        else:
            raise AssertionError("foreign authority")
        with patch.dict(packs.KEYS,lab=key.verify_key.encode().hex()):
            first = packs.install(source,one)
            two = issue("two")
            bad = source/"am/tree"
            original = bad.read_bytes()
            bad.write_bytes(bytes(len(original)))
            try:
                packs.install(source,two)
            except ValueError:
                assert packs.selected() == first
                rows.append("damaged_new_pack_preserves_previous")
            else:
                raise AssertionError("damaged revision")
            bad.write_bytes(original)
            second = packs.install(source,two)
            assert packs.selected() == second and first != second and first.is_dir()
            rows.append("signed_data_only_revision")
            assert packs.install(source,one) == first and packs.selected() == first
            rows.append("offline_model_rollback")
            rogue = first/"extra.bin"
            rogue.touch()
            try:
                packs.selected()
            except ValueError:
                rows.append("unlisted_native_input_rejected")
            else:
                raise AssertionError("unlisted file")
            with patch("psutil.virtual_memory") as memory:
                memory.return_value.available=8*1024**3
                decoder=LargeDecoder(threading.Event(),16000)
                assert decoder.state=="small:low_memory" and decoder.proc is None
                assert decoder.frame(bytes(2048),True,"привет")=="привет"
                rows.append("low_memory_small")
    report.write_text(json.dumps(rows,indent=2),"utf8")

if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
