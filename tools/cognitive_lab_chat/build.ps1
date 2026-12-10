param(
    [Parameter(Mandatory=$true)][string]$Stand,
    [Parameter(Mandatory=$true)][string]$Resources,
    [Parameter(Mandatory=$true)][string]$Python
)
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath($Stand).TrimEnd('\')
$lab = (Resolve-Path -LiteralPath 'D:\SkynetVS-Lab').Path
if ([IO.Path]::GetDirectoryName($root) -ne $lab -or (Test-Path -LiteralPath $root)) {
    throw 'Укажите новый каталог непосредственно в D:\SkynetVS-Lab.'
}
if ((Get-PSDrive D).Free -lt 25GB) { throw 'Для сборки требуется 25 ГиБ на D:.' }
$source = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$assets = (Resolve-Path -LiteralPath $Resources).Path
$interpreter = (Resolve-Path -LiteralPath $Python).Path
function Invoke-Checked($Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Ошибка процесса $Program ($LASTEXITCODE)" }
}
New-Item -ItemType Directory -Path "$root/tmp","$root/local","$root/roaming","$root/cache" | Out-Null
$env:TEMP = "$root/tmp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PIP_CACHE_DIR = "$root/cache/pip"
$env:PYINSTALLER_CONFIG_DIR = "$root/cache/pyinstaller"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$env:LOCALAPPDATA = "$root/local"
$env:APPDATA = "$root/roaming"
$src = "$root/desktop-src"
$py = "$root/env/Scripts/python.exe"
Invoke-Checked git @('clone','--local','--shared','--no-checkout',$source,$src)
Invoke-Checked git @('-C',$src,'checkout','--detach','30516bb093f3775066a381fbace5c5a6544d65f7')
Invoke-Checked git @('-C',$src,'apply',"$PSScriptRoot/desktop.patch")
Copy-Item -LiteralPath "$PSScriptRoot/desktop_chat.py" -Destination "$src/modules/desktop_chat.py"
Invoke-Checked git @('-C',$src,'add','--','desktop_preview.py','modules/desktop_home.py',
                     'modules/desktop_window.py','modules/desktop_chat.py')
Invoke-Checked git @('-C',$src,'commit','-m','Local isolated Cognitive Lab chat base')
Invoke-Checked $interpreter @('-I','-m','venv',"$root/env")
Invoke-Checked $py @('-m','pip','install','--disable-pip-version-check','-r',"$src/desktop/requirements.lock")
Invoke-Checked $py @('-I','-S','-B','-X','utf8',"$PSScriptRoot/prepare_runtime.py",$root)
Invoke-Checked $py @('-B',"$src/desktop/build.py",'--models',"$assets/models",'--voice-files',
                     "$assets/voice",'--output',"$root/build")
$dist = (Resolve-Path -LiteralPath "$root/build/dist/SkynetVS").Path
$destination = [IO.Path]::GetFullPath("$root/app")
if ($dist -ne "$root\build\dist\SkynetVS" -or $destination -ne "$root\app" -or
    (Test-Path -LiteralPath $destination)) { throw 'Неожиданный путь сборки.' }
Move-Item -LiteralPath $dist -Destination $destination
$model = "$assets/model-30ff51459d0d48c54e9016777c6b4cc2276bd9bfa08f48adf6e2cfca9acf07c1.zip"
$app = "$destination/SkynetVS.exe"
$import = Start-Process -FilePath $app -ArgumentList @('--import-small-vosk',('"' + $model + '"')) -WindowStyle Hidden -Wait -PassThru
if ($import.ExitCode -ne 0) { throw 'Не удалось импортировать проверенную копию малой Vosk.' }
$ownerProfile = "$root/local/SkynetVS-Profiles/lab/Default"
New-Item -ItemType Directory -Path $ownerProfile | Out-Null
New-Item -ItemType File -Path "$ownerProfile/.listening-paused" | Out-Null
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut("$root/SkynetVS Core Chat.lnk")
$link.TargetPath = $app
$link.WorkingDirectory = $destination
$link.Description = 'SkynetVS Desktop — экспериментальный чат Core 0.53'
$link.Save()
Write-Output "$root/SkynetVS Core Chat.lnk"
