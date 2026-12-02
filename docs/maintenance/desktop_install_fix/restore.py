"""Restore a fresh detached Lab or Preview install-fix tree from this checkpoint."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("lane",choices=("lab","preview"))
    p.add_argument("destination",type=Path)
    a=p.parse_args()
    dest=a.destination.resolve()
    subprocess.run([sys.executable,"-B",HERE.parent/"desktop_06_stability/restore.py",dest,"--lane",a.lane],check=True)
    data=subprocess.check_output(["git","show","HEAD:docs/maintenance/desktop_install_fix/candidate.patch"])
    subprocess.run(["git","apply","--index","-"],input=data,cwd=dest,check=True)
    actual=subprocess.check_output(["git","write-tree"],cwd=dest,text=True).strip()
    if actual!=json.loads((HERE/"delivery.json").read_bytes())["lanes"][a.lane]["tree"]:
        raise RuntimeError(f"Unexpected restored tree {actual}")
    subprocess.run(["git","commit","-m","Restore Desktop install fix candidate"],cwd=dest,check=True)
    print(actual)
