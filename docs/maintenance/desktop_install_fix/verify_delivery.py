"""Verify the installed Lab payload, both stable shell links and an administrative Preview image."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import winreg

def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def inventory(path):
    return {f.relative_to(path).as_posix():digest(f) for f in path.rglob("*") if f.is_file()}

def main(lab,preview,lab_dist,preview_dist,temp,out):
    import win32com.client
    sh=win32com.client.Dispatch("WScript.Shell")
    key=r"Software\SkynetVS\DesktopInstaller\lab"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key,0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as k:
        installed=Path(winreg.QueryValueEx(k,"InstallLocation")[0])
    exe=installed/"SkynetVS.exe"
    assert inventory(installed)==inventory(lab_dist)
    for folder in ("Programs","Desktop"):
        link=Path(sh.SpecialFolders(folder))/"SkynetVS Desktop Lab.lnk"
        assert link.is_file()
        found=sh.CreateShortcut(str(link))
        assert Path(found.TargetPath)==exe and found.Arguments==""
    query=ctypes.windll.msi.MsiQueryProductStateW
    query.argtypes=[ctypes.c_wchar_p]
    def product(label):
        return "{"+str(uuid.uuid5(uuid.UUID("10b4286a-380b-404b-919e-1aeaae454ea6"),label)).upper()+"}"
    assert query(product("lab/installer/0.6.5"))==5 and query(product("lab/0.6.2"))!=5
    assert not temp.exists()
    temp.mkdir()
    subprocess.run(["msiexec","/a",preview,"TARGETDIR="+str(temp),"/qn","/norestart"],check=True,timeout=150)
    found=list(temp.rglob("SkynetVS.exe"))
    assert len(found)==1 and inventory(found[0].parent)==inventory(preview_dist)
    env=dict(os.environ,LOCALAPPDATA=str(temp/"test-user"),SKYNETVS_DIAGNOSTIC_SYNC="0")
    denied=subprocess.run([found[0],"--update-lab","--probe","inspect","--profile",temp/"forbidden"],
                          env=env,timeout=30)
    assert denied.returncode!=0 and not (temp/"forbidden").exists()
    result=dict(shortcuts=["Desktop","Programs"],installed_lab_files=len(inventory(lab_dist)),
                preview_image_files=len(inventory(preview_dist)),preview_rejected_lab=denied.returncode,
                installed_product="0.6.5",runtime_base="0.6.2",lanes={})
    for lane,msi,dist in (("lab",lab,lab_dist),("preview",preview,preview_dist)):
        receipt=json.loads((dist/"_internal/desktop-build.json").read_bytes())
        assert receipt["channel"]==lane
        result["lanes"][lane]=dict(msi=msi.name,bytes=msi.stat().st_size,sha256=digest(msi),
                                  exe_sha256=digest(dist/"SkynetVS.exe"),commit=receipt["commit"],tree=receipt["tree"])
    out.write_text(json.dumps(result,indent=2)+"\n","utf8")

if __name__=="__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
