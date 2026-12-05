# Run only inside the disposable Windows Sandbox prepared by sandbox-icons.ps1.
$ErrorActionPreference='Stop'
if ($env:USERNAME -ne 'WDAGUtilityAccount' -or !(Test-Path 'C:\Kit\old.msi')) {throw 'Expected isolated guest'}
$rows=@()
try {
    foreach ($rev in @('old','new')) {
        $p=Start-Process msiexec.exe -ArgumentList "/i C:\Kit\$rev.msi /qn /norestart INSTALLFOLDER=C:\Apps\SkynetLab /l*v C:\Windows\Temp\$rev.log" -PassThru -Wait
        if($p.ExitCode){throw "MSI $rev returned $($p.ExitCode)"}
        $shell=New-Object -ComObject WScript.Shell
        $exe='C:\Apps\SkynetLab\SkynetVS.exe'
        $sha=(Get-FileHash $exe).Hash
        foreach ($folder in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))) {
            $link=$shell.CreateShortcut((Join-Path $folder 'SkynetVS Desktop Lab.lnk'))
            $icon=$link.IconLocation -replace ',\s*0$',''
            if ($link.TargetPath -ne $exe -or (Get-FileHash $icon).Hash -ne $sha){throw 'Shortcut icon or target mismatch'}
            $rows+=@{revision=$rev;location=(Split-Path -Leaf $folder);icon_sha256=$sha;target=$link.TargetPath}
        }
    }
    if ($rows[0].icon_sha256 -eq $rows[-1].icon_sha256){throw 'Icon cache did not change'}
    @{ok=$true;rows=$rows}|ConvertTo-Json -Depth 4|Set-Content C:\Results\shortcut-upgrade.json -Encoding UTF8
} catch {
    @{ok=$false;error=$_.Exception.Message;rows=$rows}|ConvertTo-Json -Depth 4|Set-Content C:\Results\shortcut-upgrade.json -Encoding UTF8
} finally {
    Start-Sleep -Seconds 3
}
