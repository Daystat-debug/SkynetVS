"""Run the Windows offline synthesizer in a supervised, disposable Windows PowerShell process."""
import base64
import os
import re
from pathlib import Path
from xml.sax.saxutils import escape

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$r = [Console]::In.ReadToEnd() | ConvertFrom-Json
$s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
try {
    $v = @([Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object {
        $_.Language -eq 'ru-RU' -and $_.Id.EndsWith(('\' + $r.token), [StringComparison]::OrdinalIgnoreCase)
    })
    if ($v.Count -ne 1) {throw 'Voice unavailable'}
    $s.Voice = $v[0]
    $s.Options.SpeakingRate = [double]$r.speed / 100
    $op = $s.SynthesizeSsmlToStreamAsync($r.ssml)
    $method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
    } | Select-Object -First 1
    $task = $method.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null,@($op))
    $stream = $task.GetAwaiter().GetResult()
    if ($stream.Size -gt 16777216) {throw 'Audio budget'}
    $inputStream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream)
    try { $inputStream.CopyTo([Console]::OpenStandardOutput()) } finally { $inputStream.Dispose() }
} finally { $s.Dispose() }
"""


def command():
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand",
            base64.b64encode(SCRIPT.encode("utf-16le")).decode("ascii")]


# Phrase pronunciation from Desktop 0.8.9, modules/desktop_voice.py.
# Keep the transcript and any displayed text untouched.

CONTACT = re.compile(r"(?<!\w)на\s+связи(?!\w)",re.I)


def edge_text(text):
    return CONTACT.sub("на свя́зи",text)


def ssml(text):
    parts = ['<speak version="1.0" xml:lang="ru-RU" xmlns="http://www.w3.org/2001/10/synthesis">']
    end = 0
    for hit in CONTACT.finditer(text):
        parts.append(escape(text[end:hit.start()]))
        parts.append('<phoneme alphabet="ipa" ph="nə svʲˈazʲɪ">'+escape(hit[0])+'</phoneme>')
        end = hit.end()
    return "".join(parts)+escape(text[end:])+"</speak>"
