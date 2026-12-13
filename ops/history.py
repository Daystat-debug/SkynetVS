"""Read-only inventory of superseded Git objects, return tags and the ported core."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import hashlib

BASE = "54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61"
TREE = "08feb4bff9a398e366bf55bd949f6891f1803560"
TAGS = ["return/2026-12-12/"+s for s in ("desktop-lab-0.8.9","main","research-core-055")]
ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git",*args],cwd=ROOT)


def inventory(ref):
    for line in git("ls-tree","-rz",ref).decode().split("\0"):
        if line:
            header,path = line.split("\t",1)
            mode,kind,oid = header.split()
            if kind!="blob" or mode not in ("100644","100755"):
                raise ValueError(path)
            yield path,oid


def verify():
    if git("rev-parse",BASE+"^{tree}").decode().strip()!=TREE:
        raise ValueError("base")
    base = dict(inventory(BASE))
    tag_ids = {t:git("rev-parse",t+"^{commit}").decode().strip() for t in TAGS}
    tags = {t:set(dict(inventory(t)).values()) for t in TAGS}
    rows = [[p,b,[t for t in TAGS if b in tags[t]]] for p,b in base.items()]
    with subprocess.Popen(["git","cat-file","--batch"],cwd=ROOT,stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        for b in sorted(set(base.values())):
            proc.stdin.write(b.encode()+b"\n")
            proc.stdin.flush()
            _,kind,size = proc.stdout.readline().split()
            raw = proc.stdout.read(int(size))
            if (proc.stdout.read(1)!=b"\n" or
                hashlib.sha1(kind+b" "+size+b"\0"+raw).hexdigest()!=b):
                raise ValueError(b)
        proc.stdin.close()
        if proc.wait():
            raise ValueError("object database")
    for name in ("action_authority","action_broker","action_contract","coordinator","timer","journal","language"):
        old = ("modules/" if name.startswith("action_") else "skynet_v2/")+name+".py"
        blob = git("show",BASE+":"+old)
        if (ROOT/"src/skynet/kernel"/(name+".py")).read_bytes()!=blob.replace(b"from modules.action_",b"from .action_"):
            raise ValueError(name)
    if git("show",BASE+":data/intents.json")!=(ROOT/"verification/intents.json").read_bytes():
        raise ValueError("training bytes")
    # The one-use foreground trial belongs to the revision that actually ran it.
    focus = "2082c41e2d8945cf3c1f78df355e23f1aa02cf69"
    report = "docs/desktop/evidence/live/focus.json"
    if git("show",focus+":"+report)!=(ROOT/report).read_bytes():
        raise ValueError("historical foreground evidence")
    sources = json.loads((ROOT/report).read_bytes())["sources"]
    for path,expected in sources.items():
        if hashlib.sha256(git("show",focus+":"+path)).hexdigest()!=expected:
            raise ValueError("historical foreground source "+path)
    print("foreground evidence",focus,len(sources),"source files")
    # The live capture preceded the revocation fix. Reconstruct that checkout
    # from build45b, never from the application under development.
    fixed = "896572812d0e3e2c83e42e037c4b2bd039001507"
    folder = "docs/desktop/evidence/"
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(git("archive","--format=zip",fixed,"src"))) as z:
        hashes = {p[4:]:hashlib.sha256(z.read(p)).hexdigest() for p in z.namelist()
                  if p.startswith("src/") and not p.endswith("/")}
    if hashes!=json.loads(git("show",fixed+":"+folder+"package/manifest.json"))["sources"]:
        raise ValueError("fixed capture tree")
    for record in ("live/loopback-45.json","live/loopback-45-sources.json","rejected-45/revoke.json"):
        if git("show",fixed+":"+folder+record)!=(ROOT/folder/record).read_bytes():
            raise ValueError(record)
    if hashlib.sha256(git("show",fixed+":verification/loopback_live.py")).hexdigest()!=(
            "37ec2241607bfdcd29490cbf2593af2264d8e51760628bd767f6adfb8fb91560"):
        raise ValueError("loopback runner")
    change = json.loads((ROOT/folder/"rejected-45/revoke.json").read_bytes())
    source = git("show",fixed+":src/skynet/desk.py")
    after = change["after"].encode()
    if source.count(after)!=1:
        raise ValueError("capture correction")
    earlier = source.replace(after,change["before"].encode())
    hashes["skynet/desk.py"] = hashlib.sha256(earlier).hexdigest()
    if {"src/"+k:v for k,v in hashes.items()}!=json.loads((ROOT/folder/"live/loopback-45-sources.json").read_bytes()):
        raise ValueError("live capture tree")
    print("loopback before revocation fix",fixed,len(hashes),"source files")
    runner = git("show",fixed+":verification/interruptions.py")
    if hashlib.sha256(runner).hexdigest()!=json.loads((ROOT/folder/"monitor-failed-46.json").read_bytes())["runner"]:
        raise ValueError("first monitor trial")
    foreground = "7a458b701ac99733bad509385c8535337b73edfe"
    report = folder+"live/foreground-46.json"
    live = json.loads(git("show",foreground+":"+report))
    if (git("show",foreground+":"+report)!=(ROOT/report).read_bytes() or
            hashlib.sha256(git("show",foreground+":verification/foreground_live.py")).hexdigest()!=live["runner"] or
            json.loads(git("show",foreground+":"+folder+"package/manifest.json"))["zip"]!=live["zip"]):
        raise ValueError("async foreground evidence")
    print("asynchronous foreground check",foreground)
    playback = "491dbcae437e27fe68c597ea5af434d3feb62eac"
    for i in range(1,7):
        report = f"docs/desktop/evidence/live/silent-{i}.json"
        data = git("show",playback+":"+report)
        if data!=(ROOT/report).read_bytes():
            raise ValueError("historical media evidence")
        if i>=5:
            for name,expected in json.loads(data)["sources"].items():
                folder = "verification" if name.startswith("silent_") else "src/skynet"
                if hashlib.sha256(git("show",playback+":"+folder+"/"+name)).hexdigest()!=expected:
                    raise ValueError("historical player source "+name)
    print("muted player",playback,"six records and final source checks")
    raw = git("show",BASE+":docs/maintenance/architecture_a1/run-1.json.gz")
    rows_a1 = [[r["id"],r["text"]] for r in json.loads(gzip.decompress(raw))["trace"]]
    if rows_a1!=json.loads(gzip.decompress((ROOT/"verification/a1.json.gz").read_bytes())):
        raise ValueError("trace")
    print("base",len(rows),"also tagged",sum(bool(r[2]) for r in rows),tag_ids)
    return dict(base=BASE,tree=TREE,tags=tag_ids,files=rows)


if __name__=="__main__":
    data = verify()
    path = ROOT/"docs/foundation/evidence/history.json.gz"
    if sys.argv[1:]==["--collect"]:
        with path.open("xb") as f:
            f.write(gzip.compress(json.dumps(data,sort_keys=True).encode(),mtime=0))
    if json.loads(gzip.decompress(path.read_bytes()))!=data:
        raise ValueError("inventory")
