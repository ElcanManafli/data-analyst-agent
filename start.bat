@echo off
chcp 65001 >nul
cd /d "%~dp0"
setlocal enabledelayedexpansion

echo ========================================
echo  Avtonom BI Agent - Baslatici
echo ========================================
echo.

REM --- 1. Virtual Muhiti Tap ---
set "VENV_PY="
if exist ".venv\Scripts\python.exe" set "VENV_PY=.venv\Scripts\python.exe"
if exist "venv\Scripts\python.exe" set "VENV_PY=venv\Scripts\python.exe"

if "!VENV_PY!"=="" (
    echo [BILGI] .venv tapilmadi, yaradilir...
    python -m venv .venv
    if !errorlevel! neq 0 (
        echo [XETA] Python tapilmadi ve ya .venv yaradila bilmedi.
        pause
        exit /b 1
    )
    set "VENV_PY=.venv\Scripts\python.exe"
)

echo [BILGI] Python hazirdir: !VENV_PY!

REM --- 2. Kitabxanalari Yoxla ve Yoxdursa Yukle ---
"!VENV_PY!" -c "import streamlit" >nul 2>&1
if !errorlevel! neq 0 (
    echo [BILGI] Kitabxanalar avtomatik yuklenir...
    "!VENV_PY!" -m pip install --default-timeout=100 --retries=10 -r requirements.txt
    if !errorlevel! neq 0 (
        echo [XETA] Kitabxanalar yuklene bilmedi. VPN/Antivirusu yoxlayin.
        pause
        exit /b 1
    )
)

REM --- 3. .env Yoxla ---
if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [BILGI] .env yaradildi.
    )
)

REM --- 4. Ollama (Varsa Arxa Planda Ac) ---
where ollama >nul 2>&1
if !errorlevel! equ 0 (
    netstat -ano | findstr ":11434" >nul 2>&1
    if !errorlevel! neq 0 (
        echo [BILGI] Ollama ise salinir...
        start /min "" ollama serve
        timeout /t 2 /nobreak >nul
    )
)

REM --- 5. Telegram Bot (Yalniz Token Varsa) ---
set "TELEGRAM_BOT_TOKEN="
if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
        if "%%a"=="TELEGRAM_BOT_TOKEN" set "TELEGRAM_BOT_TOKEN=%%b"
    )
)
if exist "telegram_bot.py" (
    if not "!TELEGRAM_BOT_TOKEN!"=="" (
        echo [BILGI] Telegram botu arxa planda ise salinir...
        start /min "" "!VENV_PY!" telegram_bot.py
    )
)

REM --- 6. Streamlit-i Baslat ---
echo.
echo [BILGI] Tetbiq acilir: http://127.0.0.1:8501
echo.
"!VENV_PY!" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --browser.gatherUsageStats false

if !errorlevel! neq 0 (
    echo.
    echo [XETA] Tetbiq basladila bilmedi.
    pause
)