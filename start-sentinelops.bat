@echo off
rem SentinelOps - run the whole platform locally and monitor THIS computer with the real agent.
rem Needs: Docker Desktop running, Git, Python 3.12 (py launcher).

rem Step 1 replaces the files of the repository, this one included, and cmd reads a running
rem batch file as it goes. So run from a copy in TEMP; the copy never changes under us.
if /i not "%~1"=="--from-copy" (
  copy /y "%~f0" "%TEMP%\sentinelops-start.bat" >nul
  "%TEMP%\sentinelops-start.bat" --from-copy "%~dp0."
)
cd /d "%~2"
title SentinelOps

docker info >nul 2>&1
if errorlevel 1 (
  echo Docker Desktop is not running. Start it, wait until it says "Engine running", then run this file again.
  pause
  exit /b 1
)

echo [1/6] Getting the latest code from GitHub...
git fetch -q origin
git checkout -q -f -B main origin/main
git log --oneline -1

echo [2/6] Sign-in settings...
if not exist .env (
  copy /y .env.example .env >nul
  rem Never keep the example's passwords: generate real ones for this computer.
  powershell -NoProfile -Command "$f='.env'; $t=Get-Content $f -Raw; $t=$t -replace 'BOOTSTRAP_ADMIN_PASSWORD=.*', ('BOOTSTRAP_ADMIN_PASSWORD=' + [guid]::NewGuid().ToString('N')); $t=$t -replace 'POSTGRES_PASSWORD=.*', ('POSTGRES_PASSWORD=' + [guid]::NewGuid().ToString('N')); Set-Content $f $t -NoNewline"
  echo     Created .env with generated passwords
)
findstr /b /c:"BOOTSTRAP_ADMIN_PASSWORD=" .env >nul
if not errorlevel 1 goto have_admin
rem An .env from before sign-in existed: add the admin once and keep it in .env.
for /f %%p in ('powershell -NoProfile -Command "[guid]::NewGuid().ToString('N')"') do set "NEWPASS=%%p"
>>.env echo.
>>.env echo # Sign-in (added by start-sentinelops.bat). Plain http on this computer, so the cookie cannot be Secure.
>>.env echo SESSION_COOKIE_SECURE=false
>>.env echo BOOTSTRAP_ADMIN_EMAIL=admin@sentinelops.local
>>.env echo BOOTSTRAP_ADMIN_PASSWORD=%NEWPASS%
echo     Created the first admin's password in .env
:have_admin
for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
  if "%%a"=="BOOTSTRAP_ADMIN_EMAIL" set "SENTINELOPS_EMAIL=%%b"
  if "%%a"=="BOOTSTRAP_ADMIN_PASSWORD" set "SENTINELOPS_PASSWORD=%%b"
)

echo [3/6] Building and starting the database, API and dashboard (first time: a few minutes)...
docker compose up -d --build --wait
if errorlevel 1 (
  echo Startup failed. Details: docker compose logs
  docker compose logs --tail 40
  pause
  exit /b 1
)

echo [4/6] Preparing the agent...
cd agent
if not exist .venv py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -e .
cd ..

echo [5/6] Adding a demo fleet (5 example servers) in a second window...
start "SentinelOps demo fleet - close to stop" /min agent\.venv\Scripts\python.exe scripts\seed_demo.py --api http://127.0.0.1:8080 --live-for 7200

echo [6/6] Opening the dashboard and monitoring this computer...
timeout /t 5 /nobreak >nul
start "" http://127.0.0.1:8080
echo.
echo ============================================================
echo   Sign in with:
echo     Email:    %SENTINELOPS_EMAIL%
echo     Password: %SENTINELOPS_PASSWORD%
echo   (kept in .env next to this file)
echo ============================================================
echo.
echo Your computer appears in the dashboard under its own name (environment: development).
echo Try: web-2 has shop-api down after about a minute - restart it from its alert.
echo Close this window or press Ctrl+C to stop the agent.
echo To stop everything later: docker compose down
echo.
agent\.venv\Scripts\python.exe scripts\local_pc_agent.py --api http://127.0.0.1:8080
pause
