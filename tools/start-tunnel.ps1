# Запуск публичного туннеля (Cloudflare Quick Tunnel) к локальному стенду.
# Требуется: стенд запущен (tools\start-all.ps1), cloudflared.exe в tools\runtime.
# Запуск:  powershell -ExecutionPolicy Bypass -File tools\start-tunnel.ps1
$ErrorActionPreference = "Continue"
$root = "C:\Users\lebzy\OneDrive\Desktop\ias-pc"
$cf = "$root\tools\runtime\cloudflared.exe"
$logDir = "$root\tools\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = "$logDir\cloudflared.log"

if (-not (Test-Path $cf)) {
  Write-Host "cloudflared.exe не найден: $cf"
  Write-Host "Скачайте: https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
  exit 1
}

# проверка, что SPA отвечает
try {
  $r = Invoke-WebRequest -Uri "http://127.0.0.1:8090" -UseBasicParsing -TimeoutSec 5
  if ($r.StatusCode -ne 200) { throw "bad status" }
} catch {
  Write-Host "Стенд на 8090 не отвечает. Сначала запустите tools\start-all.ps1"
  exit 1
}

# уже запущен?
$running = Get-Process cloudflared -ErrorAction SilentlyContinue
if ($running) {
  Write-Host "cloudflared уже запущен. Ищу адрес в логе..."
} else {
  Start-Process -FilePath $cf -ArgumentList @("tunnel", "--url", "http://127.0.0.1:8090", "--no-autoupdate", "--logfile", $log) -WindowStyle Hidden
  Start-Sleep -Seconds 15
}

for ($i = 0; $i -lt 12; $i++) {
  if (Test-Path $log) {
    $c = Get-Content $log -Raw -ErrorAction SilentlyContinue
    $m = [regex]::Match($c, "https://[a-z0-9-]+\.trycloudflare\.com")
    if ($m.Success) {
      Write-Host ""
      Write-Host "Публичный адрес: $($m.Value)" -ForegroundColor Green
      Write-Host "Откройте его в браузере с любого устройства."
      Write-Host "Лог: $log"
      exit 0
    }
  }
  Start-Sleep -Seconds 3
}
Write-Host "Не удалось получить адрес. Смотрите лог: $log"
exit 1
