@echo off
setlocal
cd /d "%~dp0"
for /f %%i in ('python -B -c "import site_config as s; s.activate(); print(s.PORT)"') do set "WORKBENCH_PORT=%%i"
if not defined WORKBENCH_PORT exit /b 1
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $svc=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort ([int]$env:WORKBENCH_PORT) -State Listen -ErrorAction SilentlyContinue; if ($svc) { $p=Get-CimInstance Win32_Process -Filter ('ProcessId='+$svc.OwningProcess); if ($p.Name -ne 'python.exe' -or -not $p.CommandLine.Contains((Resolve-Path -LiteralPath '.\server.py').Path)) {throw 'Port is used by another application'}; Stop-Process -Id $p.ProcessId -ErrorAction Stop }"
if errorlevel 1 pause
