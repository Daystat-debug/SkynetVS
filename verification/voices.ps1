param([Parameter(Mandatory=$true)][string]$Destination)
$ErrorActionPreference='Stop'
$root=[IO.Path]::GetFullPath($Destination)
if (!$root.StartsWith('D:\SkynetVS-Lab\') -or (Test-Path -LiteralPath $root)) {throw 'fresh lab directory'}
New-Item -ItemType Directory -Path $root | Out-Null
Add-Type -AssemblyName System.Speech
$voice=[System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    $voice.SelectVoice('Microsoft Irina Desktop')
    $fmt=[System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
    $phrases=@('поставь таймер на пять минут','не ставь таймер на пять минут',
               'открой блокнот','он сказал открой блокнот','отмени таймер','таймер установлен',
               'привет','выключи звук','не выключай звук','это пример закрой окно')
    for ($i=0;$i -lt $phrases.Count;$i++){
        $voice.SetOutputToWaveFile((Join-Path $root "$i.wav"),$fmt)
        $voice.Speak($phrases[$i])
        $voice.SetOutputToNull()
    }
} finally {$voice.Dispose()}
