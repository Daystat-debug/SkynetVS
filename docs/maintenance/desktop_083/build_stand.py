"""Two distinct binaries: installer 0.6.5 base (app 0.6.2) and the original 0.6.3 slot.
Only the test verifier key and loopback port differ from the accepted source trees.
"""
from pathlib import Path
import subprocess
import sys
from nacl.signing import SigningKey

HERE = Path(__file__).resolve().parent
PORT = 41863
REAL_KEY = "dd2f7bc63b328f58a766b19529d5b386bedbf602c5b9f3a8c9041e57b2fb9a97"

if __name__ == "__main__":
    root, models = map(Path, sys.argv[1:])
    root.mkdir(exist_ok=False, parents=True)
    key = SigningKey.generate()
    (root/"test.secret").write_bytes(bytes(key))
    for name in ("manager", "previous"):
        src = root/name
        restore = ([HERE.parent/"desktop_install_fix/restore.py","lab",src] if name=="manager" else
                   [HERE.parent/"desktop_06_stability/restore.py",src,"--lane","fixture"])
        subprocess.run([sys.executable,"-B",*restore],check=True)
        path=src/"modules/desktop_release.py"
        data=path.read_text("utf8")
        assert data.count(REAL_KEY)==1 and data.count("PORT = 38742")==1
        path.write_text(data.replace(REAL_KEY,key.verify_key.encode().hex()).replace("PORT = 38742",f"PORT = {PORT}"),"utf8")
        subprocess.run(["git","commit","-am","Isolated loopback and ephemeral Lab verification key"],cwd=src,check=True)
        subprocess.run([sys.executable,"-B",src/"desktop/build.py","--models",models,"--output",root/(name+"-build")],check=True)
