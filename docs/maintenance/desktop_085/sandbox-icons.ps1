param([Parameter(Mandatory)][string]$Old,[Parameter(Mandatory)][string]$New,[Parameter(Mandatory)][string]$Work)
$ErrorActionPreference='Stop'
New-Item -ItemType Directory -Path $Work -ErrorAction Stop | Out-Null
$kit=New-Item -ItemType Directory "$Work/kit"
$out=New-Item -ItemType Directory "$Work/result"
Copy-Item -LiteralPath $Old -Destination "$kit/old.msi"
Copy-Item -LiteralPath $New -Destination "$kit/new.msi"
Copy-Item -LiteralPath "$PSScriptRoot/guest-shortcuts.ps1" -Destination $kit
$config="<Configuration><Networking>Disable</Networking><ClipboardRedirection>Disable</ClipboardRedirection><AudioInput>Disable</AudioInput><MappedFolders><MappedFolder><HostFolder>$($kit.FullName)</HostFolder><SandboxFolder>C:\Kit</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder><MappedFolder><HostFolder>$($out.FullName)</HostFolder><SandboxFolder>C:\Results</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder></MappedFolders><LogonCommand><Command>powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\Kit\guest-shortcuts.ps1</Command></LogonCommand></Configuration>"
$file=Join-Path $Work 'icons.wsb'
[IO.File]::WriteAllText($file,$config)
Start-Process -FilePath "$env:SystemRoot/System32/WindowsSandbox.exe" -ArgumentList ('"'+$file+'"') -WindowStyle Hidden
