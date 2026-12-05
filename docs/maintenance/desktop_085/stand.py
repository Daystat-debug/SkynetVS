"""Make a test copy of the accepted 0.8.3 with only the previous stand's public key and port."""
from pathlib import Path
import subprocess
import sys
from nacl.signing import SigningKey

HERE=Path(__file__).resolve().parent
def run(work,stand,models,voices):
    src=work/"prior"
    subprocess.run([sys.executable,"-B",HERE.parent/"desktop_083/restore.py",src],check=True)
    release=src/"modules/desktop_release.py"
    key=SigningKey((stand/"test.secret").read_bytes()).verify_key.encode().hex()
    original="dd2f7bc63b328f58a766b19529d5b386bedbf602c5b9f3a8c9041e57b2fb9a97"
    assert key!=original and key in (stand/"manager/modules/desktop_release.py").read_text()
    release.write_text(release.read_text().replace(original,key).replace("PORT = 38742","PORT = 41863"),"utf8")
    subprocess.run(["git","commit","-am","Isolate accepted 0.8.3 for update transport test"],cwd=src,check=True)
    subprocess.run([sys.executable,"-B",src/"desktop/build.py","--models",models,"--voice-files",voices,"--output",work/"prior-build"],check=True)
    subprocess.run([sys.executable,"-B",HERE.parent/"desktop_083/archive.py",src,work/"prior-build/dist/SkynetVS",work/"prior.zip",work/"prior.json"],check=True)
if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
