"""Build the read-only Windows media inspector and generate synthetic lab files."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from vault import ROOT,LAB,verified,sha
from skynet.profile import check

RECORDER_V2_PATH = "recorder_v2.exe"
RECORDER_V2_SHA256 = "85a7b673937314a8d79f80505b0879f1e079ba3c2e66645f84168da6fa25bed9"
RECORDER_V2_META = {"path": RECORDER_V2_PATH, "sha256": RECORDER_V2_SHA256}


def compiler():
    vc = Path(os.environ["ProgramFiles(x86)"])/"Microsoft Visual Studio/2022/BuildTools/VC/Auxiliary/Build/vcvars64.bat"
    check(vc.is_file(),"need MSVC 2022 Build Tools x64 and Windows SDK")
    env = dict(os.environ)
    command = "call vcvars64.bat >nul && set"
    data = subprocess.check_output([os.environ["COMSPEC"],"/d","/u","/s","/c",command],
                                   cwd=vc.parent,encoding="utf-16le",timeout=60)
    for line in data.splitlines():
        key,_,value = line.partition("=")
        if key.upper() in ("PATH","LIB","LIBPATH","INCLUDE"):
            env[key.upper()] = value
    exe = shutil.which("cl.exe",path=env["PATH"])
    check(exe and "MSVC" in exe,"C++ compiler unavailable")
    return exe,env


def compile_cpp(src,work):
    exe,env = compiler()
    out = work/(src.stem+".exe")
    check(work.resolve()==work and LAB in work.parents and not out.exists(),"fresh directory required")
    subprocess.run([exe,"/nologo","/EHsc","/O2","/MT","/Brepro",src,"mfplat.lib","mfreadwrite.lib",
                    "mfuuid.lib","ole32.lib","uuid.lib","/link","/Brepro","/INCREMENTAL:NO"],
                   cwd=work,env=env,check=True,timeout=90)
    return out


def compile_recorder_v2(work):
    exe,env = compiler()
    src = ROOT/"ops/recorder_v2.cpp"
    out = work/(src.stem+".exe")
    check(work.resolve()==work and LAB in work.parents and not out.exists(),"fresh directory required")
    subprocess.run([exe,"/nologo","/std:c++17","/EHsc","/O2","/MT","/utf-8","/Brepro",src,
                    "mfreadwrite.lib","mfplat.lib","mfuuid.lib","ole32.lib","user32.lib","gdi32.lib","winmm.lib",
                    "d3d11.lib","dxgi.lib",
                    "/link","/Brepro","/INCREMENTAL:NO"],
                   cwd=work,env=env,check=True,timeout=90)
    return out


def recorder_v2(assets):
    dest = assets/RECORDER_V2_PATH
    check(assets.resolve()==assets and LAB in assets.parents and assets.is_dir(),"prepare lab assets first")
    with tempfile.TemporaryDirectory(dir=assets.parent) as tmp:
        exe = compile_recorder_v2(Path(tmp))
        check(sha(exe)==RECORDER_V2_SHA256,"different recorder_v2 toolchain or source")
        if not dest.exists() or sha(dest)!=RECORDER_V2_SHA256:
            os.replace(exe,dest)
        print("recorder_v2",sha(verified(assets,RECORDER_V2_META)))
    return dest


def inspector(assets):
    meta = json.loads((ROOT/"src/skynet/resources.json").read_bytes())["inspector"]
    dest = assets/meta["path"]
    check(assets.resolve()==assets and LAB in assets.parents and assets.is_dir(),"prepare lab assets first")
    with tempfile.TemporaryDirectory(dir=assets.parent) as tmp:
        exe = compile_cpp(ROOT/"src/skynet/media_check.cpp",Path(tmp))
        check(sha(exe)==meta["sha256"],"different inspector toolchain or source")
        if not dest.exists() or sha(dest)!=meta["sha256"]:
            os.replace(exe,dest)
        print("inspector",sha(verified(assets,meta)))


def fixtures(stand):
    dest = stand/"generated-media"
    check(LAB in stand.parents and stand.resolve()==stand and not dest.exists(),"fresh lab fixtures required")
    with tempfile.TemporaryDirectory(dir=stand) as tmp:
        work = Path(tmp)
        exe = compile_cpp(ROOT/"verification/media_fixture.cpp",work)
        media = work/"media"
        media.mkdir()
        for mask,name in enumerate(("tone.m4a","video.mp4","both.mp4"),1):
            subprocess.run([exe,media/name,str(mask)],timeout=30,check=True)
        media.rename(dest)
        print(dest)


if __name__=="__main__":
    stand = Path(sys.argv[1])
    inspector(stand/"assets")
    recorder_v2(stand/"assets")
    if not (stand/"generated-media").exists():
        fixtures(stand)
