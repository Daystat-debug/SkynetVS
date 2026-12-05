"""Restore only the Lab voice candidate into a new detached checkout."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EXPECTED = "737b70191f737e52a376d98e5919eee3ae1e1cdd"

if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    subprocess.run([sys.executable, "-B", HERE.parent/"desktop_install_fix/restore.py", "lab", dest], check=True)
    subprocess.run(["git","apply","--index","-"], cwd=dest, input=(HERE/"candidate.patch").read_bytes(), check=True)
    if subprocess.check_output(["git","write-tree"], cwd=dest, text=True).strip() != EXPECTED:
        raise ValueError("Unexpected shipping tree")
    subprocess.run(["git","commit","-m","Restore Desktop 0.8.2 Lab voice candidate"],cwd=dest,check=True)
