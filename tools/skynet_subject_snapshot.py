"""Read the five authorized blobs by immutable object name, without checking out main."""
import hashlib
from pathlib import Path
import subprocess
from types import MappingProxyType, SimpleNamespace

import skynet_control_path as control

MAIN = "30516bb093f3775066a381fbace5c5a6544d65f7"
ROOT = Path(__file__).resolve().parents[1]
BLOBS = MappingProxyType({
    "modules/command_fragments.py": "12043496dfbb49cb4595e3d3940e44459f530d32",
    "modules/confirmation.py": "240ae66bb9ef8e6593ce53d2013b0d6431b8fa45",
    "modules/dictation_commands.py": "1379c15e5afadf373bf93ae24204e93a11006ccf",
    "modules/hotword_utils.py": "085fa9bd37e4be72819bcbd6e43470d5f334e317",
    "modules/weather_service.py": "59a44ff26b995cf6f430113c08976043b2375074",
})


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", str(ROOT), *args], timeout=5)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Snapshot:
    commit = MAIN
    expected_commit = MAIN
    manifest = BLOBS
    lexical_flows = True

    def __init__(self):
        raw = {}
        for path, oid in self.manifest.items():
            entry = git("ls-tree", "-z", self.commit, "--", path)
            if entry != f"100644 blob {oid}\t{path}\0".encode():
                raise ValueError("manifest mismatch")
            data = git("cat-file", "blob", oid)
            if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != oid:
                raise ValueError("blob mismatch")
            raw[path] = data
        self.raw = MappingProxyType(raw)
        sources = {p: b.decode("utf8") for p, b in raw.items()}
        self.snapshot = SimpleNamespace(sources=MappingProxyType(sources))
        self.pages = {p: control.host.lab.cli.page(s) for p, s in sources.items()}

    def current(self):
        # The source of a question is this immutable manifest, independent of branch tips.
        if self.commit != self.expected_commit or set(self.raw) != set(self.manifest):
            raise control.host.Rejected("snapshot_policy")

    def span(self, path, start, end):
        raw = self.raw[path]
        lines = raw.splitlines(keepends=True)
        if not (type(start) is type(end) is int and 1 <= start <= end <= len(lines)):
            raise ValueError("invalid span")
        excerpt = b"".join(lines[start-1:end])
        ref = dict(id=f"{self.commit}:{path}:{start}-{end}", commit=self.commit, path=path, start=start, end=end,
                   blob_oid=self.manifest[path], source_sha256=digest(raw), excerpt_sha256=digest(excerpt))
        return dict(ref=ref, text=excerpt.decode("utf8"))


def original30(src, question):
    ground = SimpleNamespace(_text=lambda s, n: isinstance(s, str) and 0 < len(s.strip()) <= n)
    nominations = []
    out = control.local._investigate(None, question, None, lambda _: (src, ground), MAIN,
                                     set(BLOBS), lambda source: source.current(), nominations.append)
    out["selected"] = [nominations[0][i] for i in (0, 1, 3)] if nominations else None
    return out
