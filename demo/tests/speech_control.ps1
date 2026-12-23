# 仅在有两种系统音色的 Windows 电脑运行。使用合成声音，不采音。
param([Parameter(Mandatory=$true)][string]$Folder)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$scenarios = (Get-Content -Encoding utf8 -Raw -LiteralPath (Join-Path $PSScriptRoot '../experiments/voice.json') | ConvertFrom-Json).cases
$voices = @('Microsoft Huihui Desktop','Microsoft Kangkang')
$tts = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
try {
    for ($v = 0; $v -lt $voices.Length; $v++) {
        $tts.SelectVoice($voices[$v])
        for ($i = 0; $i -lt $scenarios.Length; $i++) {
            for ($j = 0; $j -lt $scenarios[$i].Length; $j++) {
                $tts.SetOutputToWaveFile((Join-Path $Folder "$v-$i-$j.wav"), $format)
                $tts.Speak($scenarios[$i][$j])
                $tts.SetOutputToNull()
            }
        }
    }
} finally { $tts.Dispose() }
