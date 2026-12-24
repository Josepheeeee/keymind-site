Add-Type -AssemblyName System.Speech
$tts = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
$names = @('Microsoft Huihui Desktop','Microsoft Kangkang')
$samples = @('五百元以内，必须无线，改到四百五十元以内，取消无线要求。','五百元以内，必须无线，改到四百五十元以内，无线不是必须。')
foreach ($name in $names) {
   $tts.SelectVoice($name)
   for ($n=0; $n -lt $samples.Length; $n++) {
     $tts.SetOutputToWaveFile((Join-Path $PWD.Path ($name.Split(' ')[1]+"$n.wav")), $format)
     $tts.Speak($samples[$n])
     $tts.SetOutputToNull()
   }
}
$tts.Dispose()
