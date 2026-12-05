param([Parameter(Mandatory)][string]$Folder, [Parameter(Mandatory)][string]$Report)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore,WindowsBase
$rows = foreach ($clip in (Get-ChildItem -LiteralPath $Folder -File)) {
    $player = [Windows.Media.MediaPlayer]::new()
    try {
        $player.IsMuted = $true
        $player.Open([Uri]::new($clip.FullName))
        $player.Play()
        $watch = [Diagnostics.Stopwatch]::StartNew()
        while ($watch.Elapsed.TotalSeconds -lt 12 -and $player.Position.TotalSeconds -lt 1.5) {
            $frame = [Windows.Threading.DispatcherFrame]::new()
            [void][Windows.Threading.Dispatcher]::CurrentDispatcher.BeginInvoke(
                [Windows.Threading.DispatcherPriority]::Background, [Action]{$frame.Continue=$false})
            [Windows.Threading.Dispatcher]::PushFrame($frame)
            Start-Sleep -Milliseconds 35
        }
        if ($player.Position.TotalSeconds -lt 1.5 -or !$player.HasAudio -or
            ($player.HasVideo -ne ($clip.Extension -eq '.mp4'))) {throw "Playback failed for $($clip.Name)"}
        [pscustomobject]@{file=$clip.Name; played_seconds=$player.Position.TotalSeconds
                          has_audio=$player.HasAudio; has_video=$player.HasVideo}
    } finally { $player.Close() }
}
if ($rows.Count -ne 2) {throw 'Expected two recordings'}
[IO.File]::WriteAllText($Report, ($rows | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
