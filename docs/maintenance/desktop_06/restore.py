"""Restore only the Desktop integration candidate onto the fixed published main."""
import argparse
from pathlib import Path
import subprocess

BASE = "69f5b37cacfe530a65905c13071a3367d3a7bac8"
STEPS = (("candidate.patch","a30b1e322e33eef181ce710cd77205a1fb093c7f"),
         ("lab.patch","2d4cc08f45ac7eb63ed7b8cd9dac8c126d49128f"),
         ("fixture.patch","80d186758d3c2de590b028aaaa814d081a012b0f"))


def git(*args,cwd=None,data=None):
    return subprocess.run(["git",*args],cwd=cwd,input=data,capture_output=True,check=True).stdout


def restore(dest,lane):
    if dest.exists():
        raise FileExistsError(dest)
    git("worktree","add","--detach",str(dest),BASE)
    for name,expected in STEPS[:("preview","lab","fixture").index(lane)+1]:
        patch=git("show","HEAD:docs/maintenance/desktop_06/"+name)
        git("apply","--index","-",cwd=dest,data=patch)
        tree=git("write-tree",cwd=dest).decode().strip()
        if tree!=expected:
            raise ValueError(f"{name} produced {tree}, expected {expected}")
        git("commit","-m","Restore Desktop 0.6 "+name,cwd=dest)
        print(tree)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("destination",type=Path)
    p.add_argument("--lane",choices=("preview","lab","fixture"),default="preview")
    a=p.parse_args()
    restore(a.destination.resolve(),a.lane)
