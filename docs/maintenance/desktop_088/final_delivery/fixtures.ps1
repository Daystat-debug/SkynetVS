param([Parameter(Mandatory)][string]$Folder)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$commands = [ordered]@{
    forbid = 'не вздумай делать скриншот'
    now = 'сделай скриншот сейчас'
    screen = 'запусти запись экрана'
    full = 'начни записывать весь экран сейчас'
    positive = 'сделай скриншот'
}
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
    16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$tts = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    foreach ($voice in 'Microsoft Irina Desktop','Microsoft Pavel') {
        $tts.SelectVoice($voice)
        foreach ($rate in 0,-1,1,-2,2) {
            $tts.Rate = $rate
            foreach ($key in $commands.Keys) {
                $stem = "$key-$($voice.Replace(' ', ''))-$rate"
                $tts.SetOutputToWaveFile((Join-Path $Folder "$stem.wav"), $format)
                $tts.Speak("Скайнет, " + $commands[$key])
                $tts.SetOutputToNull()
            }
        }
    }
} finally { $tts.Dispose() }
