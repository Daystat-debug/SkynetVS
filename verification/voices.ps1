param([Parameter(Mandatory=$true)][string]$Destination,[switch]$Dialogue)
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
    if ($Dialogue) {
        $phrases=@('Скайнет', 'Скайнет поставь таймер на одну минуту', 'Скайнет замолчи',
                   'Скайнет не запускай таймер', 'Скайнетик', 'Скайнет громкость сорок два процента',
                   'Сколько осталось на таймере', 'Скайнет открой блокнот', 'Поставь таймер на минуту',
                   'Скайнет напомни через минуту проверить чай', 'Скайнет хватит говорить', 'Скайнет ты тут')
    }
    for ($i=0;$i -lt $phrases.Count;$i++){
        $voice.SetOutputToWaveFile((Join-Path $root "$i.wav"),$fmt)
        $voice.Speak($phrases[$i])
        $voice.SetOutputToNull()
    }
} finally {$voice.Dispose()}
