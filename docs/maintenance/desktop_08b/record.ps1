param([Parameter(Mandatory)][string]$Out,[Parameter(Mandatory)][string]$VoiceDir)
$ErrorActionPreference='Stop'
New-Item -ItemType Directory -Path $Out -ErrorAction Stop | Out-Null
$phrases=Get-Content -Raw -Encoding utf8 (Join-Path $PSScriptRoot 'phrases.json') | ConvertFrom-Json
$v=New-Object -ComObject SAPI.SpVoice
$v.Voice=@($v.GetVoices() | Where-Object {$_.GetDescription() -match 'Irina'})[0]
$OutputEncoding=[Text.UTF8Encoding]::new($false)
for($i=0;$i -lt $phrases.Count;$i++){
  $file=New-Object -ComObject SAPI.SpFileStream
  $file.Format.Type=18
  $file.Open((Join-Path $Out ("irina-{0:d2}.wav" -f $i)),3,$false)
  $v.AudioOutputStream=$file
  $null=$v.Speak($phrases[$i]); $file.Close()
  $phrases[$i] | & (Join-Path $VoiceDir 'piper.exe') --model (Join-Path $VoiceDir 'ruslan.onnx') --espeak_data (Join-Path $VoiceDir 'espeak-ng-data') --output_file (Join-Path $Out ("ruslan-{0:d2}.wav" -f $i))
  if($LASTEXITCODE){throw "Piper $LASTEXITCODE"}
}
