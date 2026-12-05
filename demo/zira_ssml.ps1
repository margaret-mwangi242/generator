param([string]$lines, [string]$out)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = @{ narrator = @('Microsoft Zira Desktop', '<prosody rate="-12%" pitch="-4%">', '</prosody>');
        lily = @('Microsoft Zira Desktop', '<prosody rate="+4%" pitch="+38%">', '</prosody>');
        benny = @('Microsoft David Desktop', '<prosody rate="+14%" pitch="+85%">', '</prosody>') }
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($ln in (Get-Content -Raw $lines | ConvertFrom-Json)) {
  $c = $v[$ln.who]
  $txt = [System.Security.SecurityElement]::Escape($ln.text) -replace '\.\.\.', '<break time="450ms"/>' -replace '! ', '!<break time="180ms"/> '
  $x = '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US"><voice name="' + $c[0] + '">' + $c[1] + $txt + $c[2] + '</voice></speak>'
  $t = Get-Date
  $s.SetOutputToWaveFile((Join-Path $out ($ln.id + '.wav')), $fmt)
  $s.SpeakSsml($x); $s.SetOutputToNull()
  Write-Output ($ln.id + ' ' + ((Get-Date) - $t).TotalSeconds)
}
