# start_demo.ps1 — one command to make the voice agent callable. 🚀
#
# ELI10: this is the "open the salon" switch. It:
#   1. starts the backend (the brain) in its own window
#   2. starts the tunnel (your PC's temporary public address) in another
#   3. tells Twilio where to send incoming calls
# After it prints READY you can:
#   - call the salon's Twilio number yourself, or
#   - run:  venv\Scripts\python scripts\call_demo.py   (Grace calls you)
#
# Run from the backend folder:  powershell -File scripts\start_demo.ps1

$backend = Split-Path -Parent $PSScriptRoot
$cloudflared = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
$tunnelLog = "$env:TEMP\cloudflared_demo.log"

Write-Host "1/4 Starting backend..." -ForegroundColor Cyan
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "    (already running on port 8000 - reusing it)"
} else {
    Start-Process powershell -ArgumentList "-NoExit", "-Command",
        "cd '$backend'; venv\Scripts\uvicorn app.main:app --port 8000"
    do { Start-Sleep -Seconds 1 } until (
        (Test-NetConnection -ComputerName localhost -Port 8000 -WarningAction SilentlyContinue).TcpTestSucceeded)
}

Write-Host "2/4 Starting tunnel..." -ForegroundColor Cyan
if (Test-Path $tunnelLog) { Remove-Item $tunnelLog -Force }
# --protocol http2 = TCP instead of QUIC/UDP. Hard-won lesson: on slower
# networks QUIC silently drops the call audio stream while small requests
# still work — the agent goes "deaf" on real calls. TCP re-sends lost data.
Start-Process -FilePath $cloudflared -ArgumentList "tunnel", "--protocol", "http2", "--url", "http://localhost:8000" `
    -RedirectStandardError $tunnelLog -WindowStyle Minimized
$public = $null
foreach ($i in 1..30) {
    Start-Sleep -Seconds 1
    if (Test-Path $tunnelLog) {
        $m = Select-String -Path $tunnelLog -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
        if ($m -and $m.Line -match "(https://[a-z0-9-]+\.trycloudflare\.com)") { $public = $matches[1]; break }
    }
}
if (-not $public) { Write-Host "Tunnel URL never appeared - check $tunnelLog" -ForegroundColor Red; exit 1 }
Write-Host "    public address: $public"

Write-Host "3/4 Pointing Twilio at the tunnel..." -ForegroundColor Cyan
& "$backend\venv\Scripts\python.exe" "$backend\scripts\point_twilio.py" $public

Write-Host "4/4 Checking the whole chain..." -ForegroundColor Cyan
$health = Invoke-RestMethod -Uri "$public/api/health" -TimeoutSec 30
if ($health.status -eq "ok") {
    Write-Host ""
    Write-Host "READY! Grace is on the phones." -ForegroundColor Green
    Write-Host "  - Call the salon number, or run:  venv\Scripts\python scripts\call_demo.py"
    Write-Host "  - Keep both new windows open during the demo."
} else {
    Write-Host "Health check failed - is the backend window showing errors?" -ForegroundColor Red
}
