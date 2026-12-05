"""Reconstruct the exact build tree over the accepted Lab 0.8.3 sources."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EXPECTED = "8db69119a24e76f130f5062ed4ac45cd68135fb5"

if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    subprocess.run([sys.executable, "-B", HERE.parent/"desktop_083/restore.py", dest],check=True)
    subprocess.run(["git","apply","--index","-"],cwd=dest,input=(HERE/"candidate.patch").read_bytes(),check=True)
    tree = subprocess.check_output(["git","write-tree"],cwd=dest,text=True).strip()
    if tree != EXPECTED:
        raise ValueError(f"Unexpected restored tree {tree}")
    subprocess.run(["git","commit","-m","Restore Lab 0.8.4 STT candidate"],cwd=dest,check=True)
    print(tree)
