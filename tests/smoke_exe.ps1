# Exercise the packaged UI without access to the checkout's settings or runtimes.
$ErrorActionPreference = 'Stop'
$source = Join-Path (Split-Path -Parent $PSScriptRoot) 'KaraokeMaker.exe'
if (!(Test-Path -LiteralPath $source -PathType Leaf)) {
    throw 'Build KaraokeMaker.exe before running this check.'
}
$folder = Join-Path ([IO.Path]::GetTempPath()) ("KaraokeMaker-" + [guid]::NewGuid())
$exe = Join-Path $folder 'KaraokeMaker.exe'
$settings = Join-Path $folder 'ui_settings.json'
New-Item -ItemType Directory -Path $folder | Out-Null

function Get-SmokeProcess {
    # The PyInstaller one-file bootloader starts a separate GUI process.
    Get-Process -Name KaraokeMaker -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -eq $exe }
}

try {
    Copy-Item -LiteralPath $source -Destination $exe
    $launcher = Start-Process -FilePath $exe -WorkingDirectory $folder -WindowStyle Hidden -PassThru
    $timer = [Diagnostics.Stopwatch]::StartNew()
    do {
        Start-Sleep -Milliseconds 250
        if ($launcher.HasExited) {
            throw "KaraokeMaker exited before opening its window (code $($launcher.ExitCode))."
        }
        $window = Get-SmokeProcess | Where-Object {
            $_.MainWindowTitle -eq 'KaraokeMaker' -and $_.Responding
        } | Select-Object -First 1
    } until ($window -or $timer.Elapsed.TotalSeconds -ge 90)
    if (!$window) { throw 'No responsive KaraokeMaker window within 90 seconds.' }
    Write-Output "KaraokeMaker window opened (PID $($window.Id))."

    # Let Qt finish processing startup events before requesting a normal close.
    Start-Sleep -Seconds 3
    $window.Refresh()
    if ($window.HasExited -or !$window.Responding -or !$window.CloseMainWindow()) {
        throw 'KaraokeMaker did not accept the close request.'
    }
    if (!$launcher.WaitForExit(30000)) { throw 'KaraokeMaker did not exit within 30 seconds.' }
    if ($launcher.ExitCode -ne 0) { throw "KaraokeMaker exited with code $($launcher.ExitCode)." }
    $prefs = Get-Content -LiteralPath $settings -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($prefs.width -le 0 -or $prefs.height -le 0) { throw 'Invalid window preferences after exit.' }
    Write-Output 'Startup, normal shutdown and preference saving passed.'
}
finally {
    Get-SmokeProcess | Stop-Process -Force -ErrorAction SilentlyContinue
    foreach ($file in @($exe, $settings)) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    if (!(Get-ChildItem -LiteralPath $folder -Force)) { Remove-Item -LiteralPath $folder }
}
