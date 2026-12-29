# Подключение к проекту из любой точки мира (глобальный доступ)

Локальный стенд работает на `127.0.0.1`. Чтобы открыть его с телефона/другого
компьютера, используется **Cloudflare Quick Tunnel** (бесплатно, без регистрации,
HTTPS-адрес вида `https://<random>.trycloudflare.com`).

## Шаг 1. Поднять стенд

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\start-all.ps1
```
Проверка: `http://127.0.0.1:8090` открывается в браузере.

## Шаг 2. Поднять туннель

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\start-tunnel.ps1
```
Скрипт запускает `cloudflared.exe tunnel --url http://127.0.0.1:8090` и печатает
публичный адрес. Он один и обслуживает и SPA, и API (в SPA-блоке NGINX /api/v1/*
проксируется на сервисы, поэтому относительные пути работают через любой домен).

## Текущий адрес

https://neck-whilst-annex-elimination.trycloudflare.com

## Важно

- **Quick Tunnel не требует аккаунта**, но адрес **временный**: при перезапуске
  `cloudflared` он меняется. Пока процесс жив — адрес стабилен.
- Трафик проходит через Cloudflare (TLS-терминация на их стороне).
- Это демо-доступ: авторизация в проекте — демо-режим (`X-Debug-User`/`X-Debug-Roles`),
  поэтому не публикуйте так персональные данные.
- Для постоянного адреса: `cloudflared tunnel login` + named tunnel на своём домене
  (или ngrok/VPS с HTTPS-сертификатом).
