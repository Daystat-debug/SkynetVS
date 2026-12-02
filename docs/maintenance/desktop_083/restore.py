"""Restore only the Lab voice candidate into a new detached checkout."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EXPECTED = "d329fc095f9011e93bc721c282aae1d70f94bd4e"

if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    subprocess.run([sys.executable, "-B", HERE.parent/"desktop_08a_settings/restore.py", dest], check=True)
    subprocess.run(["git","apply","--index","-"], cwd=dest, input=(HERE/"candidate.patch").read_bytes(), check=True)
    if subprocess.check_output(["git","write-tree"], cwd=dest, text=True).strip() != EXPECTED:
        raise ValueError("Unexpected shipping tree")
    subprocess.run(["git","commit","-m","Restore Desktop 0.8.3 Lab voice candidate"],cwd=dest,check=True)
