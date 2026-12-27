# Compile the Unity-facing source and checks together without launching Unity or requiring NuGet.
param([string]$EditorData = "C:\Program Files\Unity\Hub\Editor\6000.4.11f1\Editor\Data")

$ErrorActionPreference = "Stop"
$compiler = Join-Path $EditorData 'DotNetSdkRoslyn\csc.dll'
$runtime = Join-Path $EditorData 'NetCoreRuntime\dotnet.exe'
$mono = Join-Path $EditorData 'MonoBleedingEdge\bin\mono.exe'
$reference = Join-Path $EditorData 'NetStandard\ref\2.1.0\netstandard.dll'
$binary = Join-Path ([System.IO.Path]::GetTempPath()) ("wheel-" + [Guid]::NewGuid().ToString("N") + ".exe")
try {
    & $runtime $compiler /nologo /nostdlib /langversion:9 /warnaserror /target:exe "/reference:$reference" "/out:$binary" (Join-Path $PSScriptRoot '..\SoundWheel.cs') (Join-Path $PSScriptRoot 'SoundWheelTests.cs')
    if ($LASTEXITCODE -ne 0) { throw "Wheel compilation failed." }
    & $mono $binary
    if ($LASTEXITCODE -ne 0) { throw "Wheel tests failed." }
}
finally {
    if (Test-Path -LiteralPath $binary) { Remove-Item -LiteralPath $binary }
}
