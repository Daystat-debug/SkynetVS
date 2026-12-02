# Run inside the disposable sandbox, with the frozen onedir mounted read-only.
$ErrorActionPreference='Stop'
if ($env:USERNAME -ne 'WDAGUtilityAccount' -or !(Test-Path 'C:\Kit\SkynetVS.exe')) {throw 'Expected isolated guest'}
try {
    Add-Type 'using System; using System.Runtime.InteropServices; public class NativeDisplay { [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr v); [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr w); [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr w, out RECT r); public struct RECT {public int left,top,right,bottom;} }'
    [void][NativeDisplay]::SetProcessDpiAwarenessContext([IntPtr](-4))
    $folder="$env:LOCALAPPDATA\SkynetVS-Profiles\lab\dpi"
    New-Item -ItemType Directory -Path $folder -Force|Out-Null
    Start-Process C:\Kit\SkynetVS.exe -ArgumentList ('--profile "'+$folder+'" --probe gui')|Out-Null
    $until=(Get-Date).AddSeconds(80)
    do {
        $worker=Get-Process SkynetVS -ErrorAction SilentlyContinue|Where-Object {$_.MainWindowTitle -eq 'SkynetVS Desktop'}|Select-Object -First 1
        if(!$worker){Start-Sleep -Milliseconds 250}
    } until ($worker -or (Get-Date) -ge $until)
    if(!$worker){throw 'No visible SkynetVS worker'}
    $hwnd=$worker.MainWindowHandle
    $rect=New-Object 'NativeDisplay+RECT'
    [void][NativeDisplay]::GetWindowRect($hwnd,[ref]$rect)
    $dpi=[NativeDisplay]::GetDpiForWindow($hwnd)
    $result=@{dpi=$dpi;width=$rect.right-$rect.left;height=$rect.bottom-$rect.top}
    $result.ok=($dpi -eq 96 -and $result.width -eq 520 -and $result.height -eq 474)
    $result|ConvertTo-Json|Set-Content C:\Results\native-dpi.json -Encoding UTF8
} catch {
    @{ok=$false;error=$_.Exception.Message}|ConvertTo-Json|Set-Content C:\Results\native-dpi.json -Encoding UTF8
}