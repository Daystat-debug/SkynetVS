"""Two clean isolated runs of the two small probes. Writes only under a new lab root."""
from pathlib import Path
import sys
import gzip
import json
import os
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from evidence import BASE, sources, sha, encode, require, ROOT


def collect(path):
    require(sys.version_info[:2]==(3,12) and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and Path.cwd().resolve()==ROOT and path.parent==Path("D:/SkynetVS-Lab").resolve(strict=True)
            and not path.exists() and shutil.disk_usage(path.parent).free>=64*1024**2,"fresh lab, 3.12 -I -S -B")
    pin = sources()
    path.mkdir()
    out = path/"evidence"
    out.mkdir()
    traces = []
    for i in (1,2):
        env = {k:os.environ[k] for k in ("PATH","SystemRoot","WINDIR","COMSPEC","PATHEXT") if k in os.environ}
        for names,folder in (("TEMP TMP TMPDIR","tmp"),("APPDATA LOCALAPPDATA HOME USERPROFILE","local"),
                             ("PIP_CACHE_DIR PYINSTALLER_CONFIG_DIR XDG_CACHE_HOME","cache")):
            d = path/f"{folder}-{i}"
            d.mkdir()
            env.update({k:str(d) for k in names.split()})
        env["SKYNETVS_DESKTOP_PROFILE"] = str(path/f"profile-{i}")
        process = subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",str(HERE/"evidence.py"),
                                  str(path/f"timer-{i}")],env=env,capture_output=True,timeout=60)
        require(not process.returncode and not process.stderr,process.stderr.decode())
        data = json.loads(process.stdout)
        for label in ("run","time"):
            raw = encode(data[label])
            (out/f"{label}-{i}.json.gz").write_bytes(gzip.compress(raw,mtime=0))
        traces.append(sha(encode(data["run"])))
    require(traces[0]==traces[1] and pin==sources(),"drift")
    summary = dict(base=BASE,sources=pin,trace=traces[0],python=sys.version.split()[0],
                   sqlite=__import__("sqlite3").sqlite_version,
                   files={p.name:sha(p.read_bytes()) for p in out.iterdir()},
                   stats={k:data["run"][k]["stats"] for k in ("probe","challenge")})
    (out/"summary.json").write_bytes((json.dumps(summary,indent=2,sort_keys=True)+"\n").encode())
    print(*traces)


if __name__=="__main__":
    collect(Path(sys.argv[1]).resolve())
