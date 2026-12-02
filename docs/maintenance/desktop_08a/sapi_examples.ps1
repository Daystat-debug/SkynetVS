param([Parameter(Mandatory)][string]$Destination)
$ErrorActionPreference = 'Stop'
$voice = New-Object -ComObject SAPI.SpVoice
$voices = $voice.GetVoices('Language=419','')
if ($voices.Count -lt 1) {throw 'No Russian Windows SAPI voice'}
$voice.Voice = $voices.Item(0)
$phrases = @('Привет. На связи.', 'Напомню через двадцать минут проверить микрофон.', 'В списке 12 напоминаний. Следующее — в 18:45. Показать остальные?')
for ($n = 0; $n -lt $phrases.Count; $n++) {
    $stream = New-Object -ComObject SAPI.SpFileStream
    $stream.Open((Join-Path $Destination ('sapi-' + ($n+1) + '.wav')), 3, $false)
    try {
        $voice.AudioOutputStream = $stream
        [void]$voice.Speak($phrases[$n], 16)
    } finally { $stream.Close() }
}
$voice.Voice.GetDescription()
