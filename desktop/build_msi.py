"""Build the standalone per-user MSI from a frozen onedir, with portable WiX 3.14.1."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
NS = uuid.UUID("10b4286a-380b-404b-919e-1aeaae454ea6")


def guid(name):
    return str(uuid.uuid5(NS, name)).upper()


def ident(prefix, value):
    return prefix + hashlib.sha256(value.encode("utf8")).hexdigest()[:28]


def node(parent, tag, **attrs):
    return ET.SubElement(parent,tag,attrs)


def dialog(ui, name, title, body, buttons):
    d = node(ui,"Dialog",Id=name,Width="300",Height="118",Title=title)
    node(d,"Control",Id="Info",Type="Text",X="14",Y="18",Width="272",Height="58",Text=body)
    for position,(label,result) in enumerate(buttons):
        btn=node(d,"Control",Id="Button"+str(position),Type="PushButton",X=str(130+80*position),
                 Y="84",Width="72",Height="18",Text=label,**({"Default":"yes"} if not position else {"Cancel":"yes"}))
        if name=="RepairDesktop" and position==0:
            node(btn,"Publish",Property="REINSTALL",Value="ALL",Order="1").text="1"
            node(btn,"Publish",Property="REINSTALLMODE",Value="amus",Order="2").text="1"
        node(btn,"Publish",Event="EndDialog",Value=result,Order="3").text="1"


def build(dist, wix, guard, out):
    if out.exists():
        raise FileExistsError(out)
    receipt=json.loads((dist/"_internal/desktop-build.json").read_bytes())
    version, lane = receipt["version"].split()[-1],receipt["channel"]
    if lane not in ("lab","preview") or receipt["install_protocol"]!=2:
        raise ValueError("Unexpected release identity")
    head=subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=ROOT,text=True).strip()
    if head!=receipt["tree"] or subprocess.check_output(["git","status","--porcelain"],cwd=ROOT):
        raise ValueError("Build from the clean Desktop source tree identified by the frozen receipt")
    out.mkdir(parents=True)
    name="SkynetVS Desktop "+lane.title()
    registry="Software\\SkynetVS\\DesktopInstaller\\"+lane
    x=ET.Element("Wix",xmlns="http://schemas.microsoft.com/wix/2006/wi")
    p=node(x,"Product",Id=guid(lane+"/installer/0.8.5"),UpgradeCode=guid(lane),Version="0.8.5",
           Language="1049",Codepage="1251",Name=name,Manufacturer="SkynetVS")
    node(p,"Package",InstallerVersion="500",Compressed="yes",InstallScope="perUser",InstallPrivileges="limited",
         Platform="x64",SummaryCodepage="1251")
    node(p,"MajorUpgrade",Schedule="afterInstallInitialize",DowngradeErrorMessage="Установлена более новая базовая версия.")
    node(p,"MediaTemplate",EmbedCab="yes",CompressionLevel="mszip")
    for key,value in (("DesktopChannel",lane),("MSIDISABLERMRESTART","1"),("ARPNOMODIFY","1")):
        node(p,"Property",Id=key,Value=value)
    node(p,"Condition",Message="Требуется установка для текущего пользователя Windows x64.").text="VersionNT64 AND NOT ALLUSERS"
    root=node(p,"Directory",Id="TARGETDIR",Name="SourceDir")
    local=node(root,"Directory",Id="LocalAppDataFolder")
    app=node(local,"Directory",Id="INSTALLFOLDER",Name=name)
    node(root,"Directory",Id="DesktopFolder")
    node(p,"Property",Id="INSTALLFOLDER",Secure="yes")
    previous=node(p,"Property",Id="PREVIOUSFOLDER")
    node(previous,"RegistrySearch",Id="FindPREVIOUSFOLDER",Root="HKCU",Key=registry,
         Name="InstallLocation",Type="raw",Win64="yes")
    default=node(p,"SetProperty",Id="INSTALLFOLDER",Value="[PREVIOUSFOLDER]",Before="CostFinalize",Sequence="both")
    default.text="PREVIOUSFOLDER AND NOT INSTALLFOLDER"
    menu=node(root,"Directory",Id="ProgramMenuFolder")
    feature=node(p,"Feature",Id="Desktop",Title=name,Level="1")
    icon=node(p,"Icon",Id="DesktopIcon.exe",SourceFile=str(dist/"SkynetVS.exe"))
    node(p,"Property",Id="ARPPRODUCTICON",Value=icon.get("Id"))
    dirs={"":app}
    components={}
    def directory(rel):
        if rel not in dirs:
            parent,_,leaf=rel.rpartition("/")
            dirs[rel]=node(directory(parent),"Directory",Id=ident("D",rel),Name=leaf)
        return dirs[rel]
    def component(parent,key):
        c=node(parent,"Component",Id=ident("C",key),Guid=guid(lane+"/"+key),Win64="yes")
        node(c,"RegistryValue",Root="HKCU",Key=registry+"\\Components",Name=ident("K",key),
             Type="integer",Value="1",KeyPath="yes")
        node(feature,"ComponentRef",Id=c.get("Id"))
        return c
    for f in sorted(dist.rglob("*")):
        if not f.is_file():
            continue
        rel=f.relative_to(dist).as_posix()
        folder=rel.rpartition("/")[0]
        if folder not in components:
            c=components[folder]=component(directory(folder),"files/"+folder)
            node(c,"RemoveFolder",Id=ident("R",folder),On="uninstall")
        node(components[folder],"File",Id="DesktopExe" if rel=="SkynetVS.exe" else ident("F",rel),
             Name=f.name,Source=str(f))
    for folder in sorted(set(dirs)-set(components)):
        node(components[""],"RemoveFolder",Id=ident("R",folder),Directory=dirs[folder].get("Id"),On="uninstall")
    node(components[""],"Shortcut",Directory=menu.get("Id"),Id="LaunchDesktop",Name=name,Target="[#DesktopExe]",WorkingDirectory="INSTALLFOLDER",Icon="DesktopIcon.exe")
    node(components[""],"Shortcut",Directory="DesktopFolder",Id="LaunchFromDesktop",Name=name,
         Target="[#DesktopExe]",WorkingDirectory="INSTALLFOLDER",Icon="DesktopIcon.exe")
    node(components[""],"RegistryValue",Root="HKCU",Key=registry,Name="InstallLocation",Type="string",Value="[INSTALLFOLDER]")
    node(p,"CustomAction",Id="LaunchInstalled",FileKey="DesktopExe",ExeCommand="",Execute="immediate",Return="asyncNoWait")
    node(p,"CustomAction",Id="ValidateFolder",BinaryKey="MaintenanceGuard",DllEntry="ValidateFolder",Return="check")
    node(p,"Binary",Id="MaintenanceGuard",SourceFile=str(guard))
    node(p,"CustomAction",Id="CheckClosed",BinaryKey="MaintenanceGuard",DllEntry="CheckDesktopClosed",Return="check")
    seq=node(p,"InstallExecuteSequence")
    node(seq,"Custom",Action="ValidateFolder",Before="InstallValidate").text="NOT REMOVE"
    node(seq,"Custom",Action="CheckClosed",Before="CostInitialize").text="1"
    ui=node(p,"UI")
    node(ui,"TextStyle",Id="Normal",FaceName="Segoe UI",Size="9")
    node(p,"Property",Id="DefaultUIFont",Value="Normal")
    start=node(ui,"Dialog",Id="StartDesktop",Width="370",Height="145",Title=name)
    node(start,"Control",Id="Label",Type="Text",X="15",Y="12",Width="340",Height="28",
         Text="Каталог установки для текущего пользователя. Ярлыки появятся на рабочем столе и в меню «Пуск».")
    node(start,"Control",Id="Path",Type="PathEdit",Property="INSTALLFOLDER",X="15",Y="48",Width="270",Height="18")
    browse=node(start,"Control",Id="Browse",Type="PushButton",X="290",Y="48",Width="65",Height="18",Text="Обзор…")
    node(browse,"Publish",Property="_BrowseProperty",Value="INSTALLFOLDER",Order="1").text="1"
    node(browse,"Publish",Event="SpawnDialog",Value="BrowseDlg",Order="2").text="1"
    node(ui,"DialogRef",Id="BrowseDlg")
    install=node(start,"Control",Id="Install",Type="PushButton",X="191",Y="105",Width="80",Height="20",Default="yes",Text="Установить")
    node(install,"Publish",Event="SetTargetPath",Value="INSTALLFOLDER",Order="1").text="1"
    node(install,"Publish",Event="EndDialog",Value="Return",Order="2").text="1"
    cancel=node(start,"Control",Id="Cancel",Type="PushButton",X="280",Y="105",Width="75",Height="20",Cancel="yes",Text="Отмена")
    node(cancel,"Publish",Event="EndDialog",Value="Exit").text="1"
    finish=node(ui,"Dialog",Id="FinishDesktop",Width="370",Height="145",Title=name)
    node(finish,"Control",Id="Location",Type="Text",X="15",Y="15",Width="340",Height="60",
         Text="Установка завершена. Каталог приложения: [INSTALLFOLDER]  Ярлыки открывают активную версию SkynetVS.")
    launch=node(finish,"Control",Id="Launch",Type="PushButton",X="151",Y="102",Width="120",Height="20",Text="Запустить SkynetVS")
    node(launch,"Publish",Event="DoAction",Value="LaunchInstalled",Order="1").text="1"
    node(launch,"Publish",Event="EndDialog",Value="Return",Order="2").text="1"
    done=node(finish,"Control",Id="Done",Type="PushButton",X="280",Y="102",Width="75",Height="20",Default="yes",Text="Готово")
    node(done,"Publish",Event="EndDialog",Value="Return").text="1"
    dialog(ui,"RepairDesktop",name,"Повторно установить файлы приложения? Удаление доступно в параметрах Windows.",
           [("Продолжить","Return"),("Отмена","Exit")])
    for ref in ("ErrorDlg","FatalError","FilesInUse","MsiRMFilesInUse","ProgressDlg","UserExit"):
        node(ui,"DialogRef",Id=ref)
    node(p,"UIRef",Id="WixUI_Common")
    for style,size in (("WixUI_Font_Normal","9"),("WixUI_Font_Bigger","12"),("WixUI_Font_Title","9")):
        node(ui,"TextStyle",Id=style,FaceName="Segoe UI",Size=size)
    node(node(ui,"AdminUISequence"),"Show",Dialog="FinishDesktop",OnExit="success")
    seq=node(ui,"InstallUISequence")
    node(seq,"Show",Dialog="StartDesktop",Before="ProgressDlg").text="NOT Installed"
    node(seq,"Show",Dialog="RepairDesktop",After="StartDesktop").text="Installed AND NOT REMOVE"
    node(seq,"Show",Dialog="FinishDesktop",OnExit="success").text="NOT REMOVE"
    wxs=out/"desktop.wxs"
    ET.ElementTree(x).write(wxs,encoding="utf-8",xml_declaration=True)
    obj=out/"desktop.wixobj"
    subprocess.run([wix/"candle.exe","-nologo","-out",obj,wxs],check=True)
    msi=out/(name.replace(" ","-")+"-Setup-0.8.5-x64.msi")
    subprocess.run([wix/"light.exe","-nologo","-ext","WixUIExtension","-cultures:ru-ru","-out",msi,obj],check=True,cwd=out)
    print(msi)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for arg in ("dist","wix","guard","out"):
        parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    build(*(p.resolve() for p in (args.dist,args.wix,args.guard,args.out)))
