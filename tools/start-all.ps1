# ИАС сборки ПК — запуск всего проекта одной командой (Windows, без Docker)
# Запуск:  powershell -ExecutionPolicy Bypass -File C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\start-all.ps1
# Требуется: PostgreSQL 16, RabbitMQ 4 (лежат в tools\runtime)
$ErrorActionPreference = "Continue"
$root = "C:\Users\lebzy\OneDrive\Desktop\ias-pc"
$rt = "$root\tools\runtime"
$py = "$root\backend\.venv\Scripts\python.exe"
$logDir = "$root\tools\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

# --- 0. остановить старые процессы ---
foreach ($port in 8001..8008) {
  $l = netstat -ano | Select-String (":" + $port + " ")
  if ($l) { $procId = ($l | Select-Object -First 1).Line.Trim().Split(" ")[-1]; Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue }
}

# --- 1. PostgreSQL (порт 5433) ---
Write-Host "[1/4] PostgreSQL 5433"
$pg = "$rt\pgsql\bin"
$up = & "$pg\pg_isready.exe" -h 127.0.0.1 -p 5433 -U ias 2>&1 | Out-String
if ($up -notmatch "accepting|принимает|приймає") {
  Start-Process -FilePath "$pg\pg_ctl.exe" -ArgumentList "start","-D","$rt\pgdata2","-l","$rt\pg.log","-o","-p 5433 -c listen_addresses=127.0.0.1" -WindowStyle Hidden
  Start-Sleep -Seconds 6
}

# --- 2. RabbitMQ (порт 5672) ---
Write-Host "[2/4] RabbitMQ 5672"
if (-not (netstat -ano | Select-String ":5672 ")) {
  $env:ERLANG_HOME = "C:\Program Files\Erlang OTP"
  $env:Path = "C:\Program Files\Erlang OTP\bin;$rt\rabbitmq_server-4.0.5\sbin;$env:Path"
  $env:RABBITMQ_BASE = "$rt\rmq"; $env:RABBITMQ_NODENAME = "rabbit@localhost"
  Start-Process -FilePath "$rt\rabbitmq_server-4.0.5\sbin\rabbitmq-server.bat" -WindowStyle Hidden -RedirectStandardOutput "$rt\rmq-out.log" -RedirectStandardError "$rt\rmq-err.log"
  Start-Sleep -Seconds 15
}

# --- 3. 8 микросервисов (демо-авторизация через X-Debug-User/X-Debug-Roles) ---
Write-Host "[3/4] Сервисы 8001-8008"
$env:AUTH_DISABLED = "true"
$env:RABBITMQ_URL = "amqp://ias:ias-rabbit@127.0.0.1:5672/%2F"
$env:RABBITMQ_EXCHANGE = "ias.events"; $env:RABBITMQ_DLX = "ias.dlx"
$env:ENABLE_OUTBOX_RELAY = "true"; $env:ENABLE_CONSUMERS = "true"; $env:SEED_DEMO_DATA = "true"
$env:INTERNAL_TOKEN = "change-me-internal-token"
$env:CATALOG_URL="http://127.0.0.1:8001"; $env:INVENTORY_URL="http://127.0.0.1:8002"
$env:CUSTOMERS_URL="http://127.0.0.1:8003"; $env:CONFIGURATOR_URL="http://127.0.0.1:8004"
$env:ORDERS_URL="http://127.0.0.1:8005"; $env:ASSEMBLY_URL="http://127.0.0.1:8006"
$env:ANALYTICS_URL="http://127.0.0.1:8007"; $env:AUDIT_URL="http://127.0.0.1:8008"
$env:LOG_LEVEL = "INFO"
$svcs = @(@("catalog",8001),@("inventory",8002),@("customers",8003),@("configurator",8004),@("orders",8005),@("assembly",8006),@("analytics",8007),@("audit",8008))
foreach ($s in $svcs) {
  $n=$s[0]; $p=$s[1]
  $env:DATABASE_URL = "postgresql+psycopg://ias_${n}:ias-pg@127.0.0.1:5433/$n"
  $env:SERVICE_NAME = $n
  $env:PYTHONPATH = "$root\backend\common;$root\backend\services\$n"
  Start-Process -FilePath $py -ArgumentList @("$root\tools\run_service.py", $n, [string]$p) -WorkingDirectory "$root\backend\services\$n" -WindowStyle Hidden -RedirectStandardOutput "$logDir\svc-$n.log" -RedirectStandardError "$logDir\svc-$n.err.log"
}
Start-Sleep -Seconds 8

# --- 4. NGINX (шлюз :80, SPA :8090) ---
Write-Host "[4/4] NGINX"
$ng = "$rt\nginx-1.27.3"
if (-not (netstat -ano | Select-String ":8090 ")) {
  Start-Process -FilePath "$ng\nginx.exe" -ArgumentList "-p","$ng\","-c","$root\tools\nginx-windows.conf" -WorkingDirectory $ng -WindowStyle Hidden
  Start-Sleep -Seconds 2
}

foreach ($s in $svcs) {
  try { $r = Invoke-WebRequest ("http://127.0.0.1:" + $s[1] + "/readyz") -UseBasicParsing -TimeoutSec 4; Write-Host ("  [" + $s[0] + "] ready " + $r.StatusCode) }
  catch { Write-Host ("  [" + $s[0] + "] NOT READY") }
}
Write-Host ""
Write-Host "Готово. Откройте в браузере: http://127.0.0.1:8090"
Write-Host "Вход: кнопки ролей на странице входа (демо-режим, без Keycloak)."