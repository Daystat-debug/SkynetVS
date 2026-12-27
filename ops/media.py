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

ENGINE_HOST_PATH = "SkynetVSEngine.exe"
ENGINE_HOST_SHA256 = "09c8588b8c1a331d6a6be518919422f08c8dfbafb81ac6e5ccf0abdf205cbaae"
ENGINE_HOST_META = {"path": ENGINE_HOST_PATH, "sha256": ENGINE_HOST_SHA256}

INSTALLER_STUB_PATH = "installer_host.exe"
INSTALLER_STUB_SHA256 = "c01a9de26836b9164d8b1997797ffaf34a4367b2b2b21ee9e2accb3f77a730d0"
INSTALLER_STUB_META = {"path": INSTALLER_STUB_PATH, "sha256": INSTALLER_STUB_SHA256}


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


def compile_engine_host(work):
    exe,env = compiler()
    rc_exe = shutil.which("rc.exe",path=env["PATH"])
    check(rc_exe,"Windows SDK resource compiler rc.exe unavailable")
    src = ROOT/"ops/engine_host.cpp"
    ico_src = ROOT/"src/skynet/ui/skynetvs.ico"
    check(src.is_file() and ico_src.is_file(),"engine_host source or icon missing")
    out = work/ENGINE_HOST_PATH
    check(work.resolve()==work and LAB in work.parents and not out.exists(),"fresh directory required")
    shutil.copyfile(ico_src,work/"skynetvs.ico")
    rc_body = (
        '#include <winver.h>\n'
        '1 ICON "skynetvs.ico"\n'
        '\n'
        '1 VERSIONINFO\n'
        'FILEVERSION 0,9,33,0\n'
        'PRODUCTVERSION 0,9,33,0\n'
        'FILEFLAGSMASK 0x3fL\n'
        'FILEFLAGS 0x0L\n'
        'FILEOS VOS_NT_WINDOWS32\n'
        'FILETYPE VFT_APP\n'
        'FILESUBTYPE 0x0L\n'
        'BEGIN\n'
        '    BLOCK "StringFileInfo"\n'
        '    BEGIN\n'
        '        BLOCK "040904b0"\n'
        '        BEGIN\n'
        '            VALUE "CompanyName", "SkynetVS\\0"\n'
        '            VALUE "FileDescription", "SkynetVS Neural Engine\\0"\n'
        '            VALUE "FileVersion", "0.9.33.0\\0"\n'
        '            VALUE "InternalName", "SkynetVSEngine.exe\\0"\n'
        '            VALUE "OriginalFilename", "SkynetVSEngine.exe\\0"\n'
        '            VALUE "ProductName", "SkynetVS\\0"\n'
        '            VALUE "ProductVersion", "0.9.33.0\\0"\n'
        '        END\n'
        '    END\n'
        '    BLOCK "VarFileInfo"\n'
        '    BEGIN\n'
        '        VALUE "Translation", 0x0409, 1200\n'
        '    END\n'
        'END\n'
    )
    (work/"engine_host.rc").write_bytes(rc_body.encode("utf-8"))
    subprocess.run([rc_exe,"/nologo","/fo","engine_host.res","engine_host.rc"],
                   cwd=work,env=env,check=True,timeout=60)
    subprocess.run([exe,"/nologo","/std:c++17","/EHsc","/O2","/MT","/utf-8","/Brepro",src,
                    "engine_host.res","/link","/Brepro","/INCREMENTAL:NO","/PDBALTPATH:%_PDB%",
                    "/OUT:"+ENGINE_HOST_PATH],
                   cwd=work,env=env,check=True,timeout=90)
    return out


def engine_host(assets):
    dest = assets/ENGINE_HOST_PATH
    check(assets.resolve()==assets and LAB in assets.parents and assets.is_dir(),"prepare lab assets first")
    with tempfile.TemporaryDirectory(dir=assets.parent) as tmp:
        exe = compile_engine_host(Path(tmp))
        check(sha(exe)==ENGINE_HOST_SHA256,"different engine_host toolchain or source")
        if not dest.exists() or sha(dest)!=ENGINE_HOST_SHA256:
            os.replace(exe,dest)
        print("engine_host",sha(verified(assets,ENGINE_HOST_META)))
    return dest


def compile_installer_host(work):
    exe,env = compiler()
    rc_exe = shutil.which("rc.exe",path=env["PATH"])
    check(rc_exe,"Windows SDK resource compiler rc.exe unavailable")
    src = ROOT/"ops/installer_host.cpp"
    ico_src = ROOT/"src/skynet/ui/skynetvs.ico"
    check(src.is_file() and ico_src.is_file(),"installer_host source or icon missing")
    out = work/INSTALLER_STUB_PATH
    check(work.resolve()==work and LAB in work.parents and not out.exists(),"fresh directory required")
    shutil.copyfile(ico_src,work/"skynetvs.ico")
    manifest_body = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">\n'
        '  <assemblyIdentity version="0.9.35.0" processorArchitecture="amd64" '
        'name="SkynetVS.Desktop.Setup" type="win32"/>\n'
        '  <description>SkynetVS Desktop Setup</description>\n'
        '  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">\n'
        '    <security>\n'
        '      <requestedPrivileges>\n'
        '        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>\n'
        '      </requestedPrivileges>\n'
        '    </security>\n'
        '  </trustInfo>\n'
        '  <dependency>\n'
        '    <dependentAssembly>\n'
        '      <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" '
        'version="6.0.0.0" processorArchitecture="amd64" publicKeyToken="6595b64144ccf1df" language="*"/>\n'
        '    </dependentAssembly>\n'
        '  </dependency>\n'
        '  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">\n'
        '    <application>\n'
        '      <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>\n'
        '    </application>\n'
        '  </compatibility>\n'
        '  <application xmlns="urn:schemas-microsoft-com:asm.v3">\n'
        '    <windowsSettings>\n'
        '      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>\n'
        '      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>\n'
        '    </windowsSettings>\n'
        '  </application>\n'
        '</assembly>\n'
    )
    (work/"installer_host.manifest").write_bytes(manifest_body.encode("utf-8"))
    rc_body = (
        '#include <winver.h>\n'
        '1 ICON "skynetvs.ico"\n'
        '1 24 "installer_host.manifest"\n'
        '\n'
        '1 VERSIONINFO\n'
        'FILEVERSION 0,9,35,0\n'
        'PRODUCTVERSION 0,9,35,0\n'
        'FILEFLAGSMASK 0x3fL\n'
        'FILEFLAGS 0x0L\n'
        'FILEOS VOS_NT_WINDOWS32\n'
        'FILETYPE VFT_APP\n'
        'FILESUBTYPE 0x0L\n'
        'BEGIN\n'
        '    BLOCK "StringFileInfo"\n'
        '    BEGIN\n'
        '        BLOCK "040904b0"\n'
        '        BEGIN\n'
        '            VALUE "CompanyName", "SkynetVS\\0"\n'
        '            VALUE "FileDescription", "SkynetVS Desktop Setup\\0"\n'
        '            VALUE "FileVersion", "0.9.35.0\\0"\n'
        '            VALUE "InternalName", "SkynetVS-Setup.exe\\0"\n'
        '            VALUE "OriginalFilename", "SkynetVS-Setup.exe\\0"\n'
        '            VALUE "ProductName", "SkynetVS\\0"\n'
        '            VALUE "ProductVersion", "0.9.35.0\\0"\n'
        '        END\n'
        '    END\n'
        '    BLOCK "VarFileInfo"\n'
        '    BEGIN\n'
        '        VALUE "Translation", 0x0409, 1200\n'
        '    END\n'
        'END\n'
    )
    (work/"installer_host.rc").write_bytes(rc_body.encode("utf-8"))
    subprocess.run([rc_exe,"/nologo","/fo","installer_host.res","installer_host.rc"],
                   cwd=work,env=env,check=True,timeout=60)
    subprocess.run([exe,"/nologo","/std:c++17","/EHsc","/O2","/MT","/utf-8","/Brepro",src,
                    "installer_host.res",
                    "kernel32.lib","user32.lib","gdi32.lib","comctl32.lib","shell32.lib",
                    "ole32.lib","uuid.lib","advapi32.lib","bcrypt.lib","cabinet.lib",
                    "/link","/SUBSYSTEM:WINDOWS","/MANIFEST:NO","/Brepro","/INCREMENTAL:NO",
                    "/PDBALTPATH:%_PDB%","/OUT:"+INSTALLER_STUB_PATH],
                   cwd=work,env=env,check=True,timeout=90)
    return out


def installer_host(dest_dir):
    dest = dest_dir/INSTALLER_STUB_PATH
    check(dest_dir.resolve()==dest_dir and LAB in dest_dir.parents and dest_dir.is_dir(),"prepare lab dir first")
    with tempfile.TemporaryDirectory(dir=dest_dir) as tmp:
        exe = compile_installer_host(Path(tmp))
        check(sha(exe)==INSTALLER_STUB_SHA256,"different installer_host toolchain or source")
        if not dest.exists() or sha(dest)!=INSTALLER_STUB_SHA256:
            os.replace(exe,dest)
        print("installer_host",sha(verified(dest_dir,INSTALLER_STUB_META)))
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
    engine_host(stand/"assets")
    if not (stand/"generated-media").exists():
        fixtures(stand)
