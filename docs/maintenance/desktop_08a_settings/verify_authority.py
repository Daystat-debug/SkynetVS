"""Confirm public channel identity and rejection of the stand's separately signed metadata."""
import json
from pathlib import Path
import sys
import urllib.request
from tempfile import TemporaryDirectory

from stage_accepted import stage

if __name__=="__main__":
    src, archive, stand, output=map(Path,sys.argv[1:])
    sys.path.insert(0,str(src.resolve()))
    from modules.desktop_updates import verify, Refused, META_LIMIT
    with TemporaryDirectory() as root:
        dest=Path(root)/"catalog"
        try:
            stage(src,archive,stand,dest)
        except Refused:
            if dest.exists():
                raise AssertionError("Rejected release altered destination")
        else:
            raise AssertionError("Test authority trusted by shipping Lab")
    with urllib.request.urlopen("http://127.0.0.1:38742/v1/lab/release.json",timeout=4) as response:
        raw=response.read(META_LIMIT+1)
    release=verify(raw,"lab")
    output.write_text(json.dumps(dict(live_lab=release.version,live_sha256=release.digest,
                    live_tree=release.tree,fixture_rejected_by_shipping_lab=True),indent=2)+"\n","utf8")
