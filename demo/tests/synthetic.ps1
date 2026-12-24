# PowerShell 7 + Microsoft Huihui Desktop。仅合成演示句，不打开麦克风。
param([switch]$Batch, [switch]$Sentences, [switch]$Audition)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$folder = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ('keymind-tts-' + [guid]::NewGuid()))
$names = @('Microsoft Huihui Desktop')
$samples = @('五百元以内，必须无线，改到四百五十元以内，取消无线要求。')
if ($Batch) {
    $names += 'Microsoft Kangkang'
    $samples += '五百元以内，必须无线，改到四百五十元以内，无线不是必须。'
}
if ($Sentences) {
    $samples = @($samples -replace '，', '。')
}
if ($Audition) {
    $names = @('Microsoft Huihui Desktop', 'Microsoft Kangkang', 'Microsoft Huihui Desktop')
    $samples = @('我要听听左边这款键盘的声音。', '换右边听听。', '停止试听。')
}
$tts = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
    for ($n = 0; $n -lt $names.Length; $n++) {
        $name = $names[$n]
        $tts.SelectVoice($name)
        for ($i = 0; $i -lt $samples.Length; $i++) {
            if ($Audition -and $n -ne $i) { continue }
            $path = Join-Path $folder.FullName ($name.Split(' ')[1] + "$i.wav")
            $tts.SetOutputToWaveFile($path, $format)
            $tts.Speak($samples[$i])
            $tts.SetOutputToNull()
        }
    }
} finally {
    $tts.Dispose()
}
Write-Output $folder.FullName
