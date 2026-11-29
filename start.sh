#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "========================================"
echo " Avtonom BI Agent - Baslatici"
echo "========================================"
echo

# --- Step 1: Check Python ---
if ! command -v python3 &>/dev/null && ! command -v python &>/dev/null; then
    echo "[HATA] Python tapilmadi. Python'u yukleyin."
    read -p "Devam etmek icin bir basin..."
    exit 1
fi

PYTHON_CMD="python3"
if ! command -v python3 &>/dev/null; then
    PYTHON_CMD="python"
fi

# --- Step 2: Virtual Environment ---
VENV_DIR=""
if [ -f ".venv/pyvenv.cfg" ]; then
    VENV_DIR=".venv"
elif [ -f "venv/pyvenv.cfg" ]; then
    VENV_DIR="venv"
fi

if [ -z "$VENV_DIR" ]; then
    echo "[BILGI] Sanal ortam tapilmadi. .venv yaradilir..."
    $PYTHON_CMD -m venv .venv
    VENV_DIR=".venv"
    echo "[BILGI] Bagimliliklar yuklenir (pip install -r requirements.txt)..."
    .venv/bin/pip install -r requirements.txt
else
    echo "[BILGI] Sanal ortam tapildi: $VENV_DIR"
fi

# --- Activate virtual environment ---
# shellcheck source=/dev/null
source "$VENV_DIR/bin/activate"

# --- Step 3: Environment File (.env) ---
if [ ! -f ".env" ]; then
    if [ -f ".env.example" ]; then
        echo "[BILGI] .env fayli tapilmadi, .env.example'dan kopyalama aparilir..."
        cp .env.example .env
        echo "[XATIRLA] Cloud modeler (Gemini/OpenRouter) usunsa .env faylina API acarlari elave edin."
    fi
fi

# --- Read TELEGRAM_BOT_TOKEN from .env (if file exists) ---
TELEGRAM_BOT_TOKEN=""
if [ -f ".env" ]; then
    # shellcheck disable=SC2046
    export $(grep -v '^#' .env | grep -v '^$' | xargs) 2>/dev/null || true
    TELEGRAM_BOT_TOKEN="${TELEGRAM_BOT_TOKEN:-}"
fi

# --- Step 4: Optional Local Ollama Check (Non-Blocking) ---
if command -v ollama &>/dev/null; then
    echo "[BILGI] Ollama tapildi."
    if ! ss -tlnp 2>/dev/null | grep -q ":11434" && ! netstat -tlnp 2>/dev/null | grep -q ":11434"; then
        echo "[BILGI] Ollama serve baslatilir..."
        ollama serve &
        sleep 2
    else
        echo "[BILGI] Ollama zaten calisir (port 11434)."
    fi
else
    echo "[BILGI] Ollama tapilmedi. Bulut provayderler (Gemini/OpenRouter) hazirdir."
fi

# --- Step 5: Optional Telegram Bot (only if script exists and token is set) ---
if [ -f "telegram_bot.py" ] && [ -n "$TELEGRAM_BOT_TOKEN" ]; then
    echo "[BILGI] Telegram botu baslatilir (arka plana)..."
    python telegram_bot.py &
else
    if [ ! -f "telegram_bot.py" ]; then
        echo "[BILGI] telegram_bot.py tapilmadi. Telegram botu atlanir."
    elif [ -z "$TELEGRAM_BOT_TOKEN" ]; then
        echo "[BILGI] TELEGRAM_BOT_TOKEN bos veya yanlisch. Telegram botu atlanir."
    fi
fi

# --- Step 6: Launch Streamlit App ---
echo
echo "[BILGI] Avtonom BI Agent baslatiliyor: http://127.0.0.1:8501"
echo

streamlit run app.py --server.address 127.0.0.1 --server.port 8501