# Fetch the four Creative Commons source videos from Wikimedia once, politely.
#
# Wikimedia rate-limits automated clients (HTTP 429) on upload.wikimedia.org.
# This script downloads each published 1080p VP9 transcode in a single curl
# request, one file at a time, with a long cooldown between files. It never
# runs requests in parallel and it resumes rather than restarting a partial file.
#
# Usage:
#   pwsh -File tools/fetch_cc_sources.ps1
#
# Files land in assets/cc/ and are consumed by sources/clips.yaml via local_file.

$ErrorActionPreference = "Stop"

$ua = "ZERO/1.0 (local authorized-footage pipeline; single sequential fetch)"

$targets = @(
    @{
        Name = "city-at-night.webm"
        Url  = "https://upload.wikimedia.org/wikipedia/commons/transcoded/c/cd/City_at_night.webm/City_at_night.webm.1080p.vp9.webm"
    },
    @{
        Name = "tomitztunnel.webm"
        Url  = "https://upload.wikimedia.org/wikipedia/commons/transcoded/6/65/Fahrt_durch_den_Tomitztunnel_1.webm/Fahrt_durch_den_Tomitztunnel_1.webm.1080p.vp9.webm"
    },
    @{
        Name = "marine-drive.webm"
        Url  = "https://upload.wikimedia.org/wikipedia/commons/transcoded/5/5b/Timelapse_at_Marine_Drive_Mumbai.webm/Timelapse_at_Marine_Drive_Mumbai.webm.1080p.vp9.webm"
    },
    @{
        Name = "mango-avenue.webm"
        Url  = "https://upload.wikimedia.org/wikipedia/commons/transcoded/1/16/Traffic_situation_in_Mango_Avenue_Cebu_City.webm/Traffic_situation_in_Mango_Avenue_Cebu_City.webm.1080p.vp9.webm"
    }
)

$dir = Join-Path $PSScriptRoot "..\assets\cc"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$dir = (Resolve-Path $dir).Path

$minBytes = 1MB
$cooldown = 120

Write-Output "Target directory: $dir"
Write-Output "Cooling down $cooldown s before the first request (recent 429s)."
Start-Sleep -Seconds $cooldown

$ok = 0
foreach ($t in $targets) {
    $dest = Join-Path $dir $t.Name
    if ((Test-Path $dest) -and ((Get-Item $dest).Length -gt $minBytes)) {
        Write-Output "SKIP  $($t.Name) already present ($((Get-Item $dest).Length) bytes)"
        $ok++
        continue
    }

    Write-Output "GET   $($t.Name)"
    $code = & curl.exe -sS -A $ua -C - --max-time 900 -o $dest -w "%{http_code}" $t.Url
    $size = if (Test-Path $dest) { (Get-Item $dest).Length } else { 0 }
    Write-Output "      http=$code bytes=$size"

    if ($size -lt $minBytes) {
        Write-Output "FAIL  $($t.Name) (too small; likely a 429 body)"
        if (Test-Path $dest) { Remove-Item $dest -Force }
    } else {
        $probe = & ffprobe -v error -select_streams v:0 `
            -show_entries stream=width,height,codec_name -show_entries format=duration `
            -of default=noprint_wrappers=1 $dest 2>&1
        Write-Output ($probe | ForEach-Object { "      $_" })
        if ($LASTEXITCODE -eq 0) { $ok++ } else { Write-Output "FAIL  $($t.Name) unreadable" }
    }

    if ($t -ne $targets[-1]) {
        Write-Output "      cooling down $cooldown s"
        Start-Sleep -Seconds $cooldown
    }
}

Write-Output "DONE  $ok/$($targets.Count) sources ready"
