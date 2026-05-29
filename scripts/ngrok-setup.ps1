# Save your ngrok authtoken locally (one-time). Run from repo root: npm run ngrok:setup
#Requires -Version 5.1
$ErrorActionPreference = "Stop"

Write-Host ""
Write-Host "Checking ngrok..." -ForegroundColor Cyan
& ngrok version
if ($LASTEXITCODE -ne 0) {
    Write-Host "ngrok not found on PATH. Install from https://ngrok.com/download or: winget install ngrok.ngrok" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Opening your ngrok authtoken page in the browser..." -ForegroundColor Yellow
Start-Process "https://dashboard.ngrok.com/get-started/your-authtoken"

Write-Host ""
Write-Host "Copy the full authtoken from that page, then paste it here (right-click or Ctrl+V)." -ForegroundColor Yellow
Write-Host "Do not type PASTE_TOKEN_HERE. Do not add a leading dollar sign." -ForegroundColor DarkGray
$raw = Read-Host "Authtoken"

if ([string]::IsNullOrWhiteSpace($raw)) {
    Write-Host "No token entered. Exiting." -ForegroundColor Red
    exit 1
}

$token = $raw.Trim().Trim('"').Trim("'")
if ($token.StartsWith('$')) {
    $token = $token.Substring(1).Trim()
}
if ($token -eq "PASTE_TOKEN_HERE" -or $token.Length -lt 24) {
    Write-Host "That does not look like a valid ngrok authtoken. Copy the real value from the dashboard and run this script again." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Saving authtoken..." -ForegroundColor Cyan
& ngrok config add-authtoken $token
exit $LASTEXITCODE
