@echo off
chcp 65001 >nul
cd /d "%~dp0"
setlocal enabledelayedexpansion

echo ========================================
echo  Avtonom BI Agent
echo ========================================
echo.

for %%P in (8000 3000) do (
    netstat -ano -p tcp | findstr /R /C:":%%P .*LISTENING" >nul
    if not errorlevel 1 (
        echo [XETA] %%P portu istifade olunur. Movcud servisi dayandirin ve yeniden yoxlayin.
        pause
        exit /b 1
    )
)

set "VENV_PY="
if exist ".venv\Scripts\python.exe" set "VENV_PY=.venv\Scripts\python.exe"
if exist "venv\Scripts\python.exe" set "VENV_PY=venv\Scripts\python.exe"

if "!VENV_PY!"=="" (
    echo [BILGI] Python virtual muhiti yaradilir...
    python -m venv .venv
    if errorlevel 1 goto :python_error
    set "VENV_PY=.venv\Scripts\python.exe"
)

"!VENV_PY!" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
    echo [XETA] Python 3.10+ teleb olunur.
    pause
    exit /b 1
)

"!VENV_PY!" -c "import backend.main" >nul 2>&1
if errorlevel 1 (
    echo [BILGI] Python asiliqlari qurasdirilir...
    "!VENV_PY!" -m pip install --default-timeout=100 --retries=10 -r requirements.txt
    if errorlevel 1 goto :python_error
)

where node >nul 2>&1
if errorlevel 1 (
    echo [XETA] Node.js tapilmadi. Node.js qurasdirin: https://nodejs.org/
    pause
    exit /b 1
)
where npm >nul 2>&1
if errorlevel 1 (
    echo [XETA] npm tapilmadi. Node.js ve npm qurasdirin: https://nodejs.org/
    pause
    exit /b 1
)
node -e "const [major, minor] = process.versions.node.split('.').map(Number); process.exit(major < 20 || (major === 20 && minor < 9) ? 1 : 0)" >nul 2>&1
if errorlevel 1 (
    echo [XETA] Node.js 20.9+ teleb olunur.
    pause
    exit /b 1
)

if not exist ".env" if exist ".env.example" (
    copy ".env.example" ".env" >nul
    echo [BILGI] .env yaradildi; ehtiyac varsa API acarlarini elave edin.
)

if not exist "frontend\node_modules\next\package.json" (
    echo [BILGI] Frontend asiliqlari qurasdirilir...
    pushd frontend
    call npm ci
    set "NPM_EXIT=!errorlevel!"
    popd
    if not "!NPM_EXIT!"=="0" (
        echo [XETA] Frontend asiliqlari qurasdirila bilmedi.
        pause
        exit /b 1
    )
)

where ollama >nul 2>&1
if !errorlevel! equ 0 (
    netstat -ano | findstr ":11434" >nul 2>&1
    if !errorlevel! neq 0 (
        echo [BILGI] Ollama ise salinir...
        start /min "" ollama serve
    )
)

set "TELEGRAM_BOT_TOKEN="
if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
        if "%%a"=="TELEGRAM_BOT_TOKEN" set "TELEGRAM_BOT_TOKEN=%%b"
    )
)
if not "!TELEGRAM_BOT_TOKEN!"=="" if exist "telegram_bot.py" (
    echo [BILGI] Telegram botu ise salinir...
    start "BI Telegram Bot" /min "!CD!\!VENV_PY!" telegram_bot.py
)

echo.
echo [BILGI] Backend: http://127.0.0.1:8000
echo [BILGI] Frontend: http://localhost:3000
echo.
start "BI Backend" /min "!CD!\!VENV_PY!" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
pushd frontend
start "BI Frontend" /min cmd /k npm run dev -- --port 3000
popd

timeout /t 5 /nobreak >nul
start "" "http://localhost:3000"
echo [BILGI] Tetbiq acilir. Dayandirmaq ucun backend ve frontend pencerelerini baglayin.
exit /b 0

:python_error
echo [XETA] Python ve ya asiliqlar hazir deyil. Python 3.10+ qurasdirildigini yoxlayin.
pause
exit /b 1
