# Windows PowerShell, WinRT. No output image, playback, display, or network.
$Path=$env:SV_VIDEO_FILE
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Drawing
$null=[Windows.Media.Editing.MediaComposition,Windows.Media.Editing,ContentType=WindowsRuntime]
$null=[Windows.Media.Editing.MediaClip,Windows.Media.Editing,ContentType=WindowsRuntime]
$null=[Windows.Media.Editing.VideoFramePrecision,Windows.Media.Editing,ContentType=WindowsRuntime]
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.ImageStream,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$method=[System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Length -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
}|Select-Object -First 1
function Read-Operation($op,$type) {
    $task=$method.MakeGenericMethod($type).Invoke($null,@($op))
    return $task.GetAwaiter().GetResult()
}
$movie=[Windows.Media.Editing.MediaComposition]::new()
$add=[System.Collections.Generic.ICollection[Windows.Media.Editing.MediaClip]].GetMethod("Add")
$null=[Windows.Media.Editing.EmbeddedAudioTrack,Windows.Media.Editing,ContentType=WindowsRuntime]
$count=[System.Collections.Generic.IReadOnlyCollection[Windows.Media.Editing.EmbeddedAudioTrack]].GetProperty("Count")
if (!$Path) {
    $null=[Windows.UI.Colors,Windows.UI,ContentType=WindowsRuntime]
    foreach ($color in ([Windows.UI.Colors]::Red,[Windows.UI.Colors]::Blue)) {
        $clip=[Windows.Media.Editing.MediaClip]::CreateFromColor($color,[TimeSpan]::FromSeconds(1))
        $add.Invoke($movie.Clips,@($clip))
    }
} else {
    $file=Read-Operation ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
    $clip=Read-Operation ([Windows.Media.Editing.MediaClip]::CreateFromFileAsync($file)) ([Windows.Media.Editing.MediaClip])
    $add.Invoke($movie.Clips,@($clip))
}
if ($Path) {$info=$clip.GetVideoEncodingProperties()}
$span=$movie.Duration.TotalSeconds
$tracks=$count.GetValue($clip.EmbeddedAudioTracks)
if ($span -le 1 -or $tracks -ne 0) {throw 'timeline or audio'}
$varied=$false
$decoded=0
foreach ($fraction in (0.25,0.75)) {
    $op=$movie.GetThumbnailAsync([TimeSpan]::FromSeconds($span*$fraction),64,36,[Windows.Media.Editing.VideoFramePrecision]::NearestFrame)
    $img=Read-Operation $op ([Windows.Graphics.Imaging.ImageStream])
    $stream=[IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($img)
    try {
        $bitmap=[System.Drawing.Bitmap]::new($stream)
        try {
            if ($bitmap.Width -ne 64 -or $bitmap.Height -ne 36) {throw 'dimensions'}
            $min=1.0
            $max=0.0
            for($i=0;$i -lt 64;$i+=2) {
                for($j=0;$j -lt 36;$j+=2) {
                    $level=$bitmap.GetPixel($i,$j).GetBrightness()
                    $max=[Math]::Max($max,[double]$level)
                    $min=[Math]::Min($min,[double]$level)
                }
            }
            if ($max-$min -gt 0.04) {$varied=$true}
            $decoded++
        } finally {$bitmap.Dispose()}
    } finally {$stream.Dispose()}
}
@{decoder='Windows.Media.Editing';codec=$info.Subtype;audio_streams=$tracks
  width=$info.Width;height=$info.Height;decoded=$decoded;span_s=$span;nonuniform=$varied}|ConvertTo-Json -Compress
