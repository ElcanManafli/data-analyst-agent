#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

echo "========================================"
echo " Avtonom BI Agent"
echo "========================================"
echo

port_in_use() {
    local port="$1"
    if command -v ss >/dev/null 2>&1; then
        ss -ltn 2>/dev/null | grep -Eq "[:.]${port}[[:space:]]"
    elif command -v netstat >/dev/null 2>&1; then
        netstat -an 2>/dev/null | grep -E "[:.]${port}[[:space:]]" | grep -q LISTEN
    else
        return 1
    fi
}

for port in 8000 3000; do
    if port_in_use "$port"; then
        echo "[XETA] $port portu istifade olunur. Movcud servisi dayandirin ve yeniden yoxlayin."
        exit 1
    fi
done

if ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
    echo "[XETA] Python tapilmadi. Python 3.10+ qurasdirin."
    exit 1
fi

PYTHON_CMD="python3"
if ! command -v python3 >/dev/null 2>&1; then
    PYTHON_CMD="python"
fi

if [ -x ".venv/bin/python" ]; then
    VENV_DIR=".venv"
elif [ -x "venv/bin/python" ]; then
    VENV_DIR="venv"
else
    echo "[BILGI] Python virtual muhiti yaradilir..."
    "$PYTHON_CMD" -m venv .venv
    VENV_DIR=".venv"
fi

VENV_PY="$VENV_DIR/bin/python"
if ! "$VENV_PY" -c "import sys; sys.exit(sys.version_info < (3, 10))" >/dev/null 2>&1; then
    echo "[XETA] Python 3.10+ teleb olunur."
    exit 1
fi

if ! "$VENV_PY" -c "import backend.main" >/dev/null 2>&1; then
    echo "[BILGI] Python asılılıqları quraşdırılır..."
    "$VENV_PY" -m pip install --default-timeout=100 --retries=10 -r requirements.txt
fi

if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
    echo "[XETA] Node.js ve npm tapilmadi. Node.js qurasdirin: https://nodejs.org/"
    exit 1
fi
if ! node -e "const [major, minor] = process.versions.node.split('.').map(Number); process.exit(major < 20 || (major === 20 && minor < 9) ? 1 : 0)" >/dev/null 2>&1; then
    echo "[XETA] Node.js 20.9+ teleb olunur."
    exit 1
fi

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
    cp .env.example .env
    echo "[BILGI] .env yaradildi; ehtiyac varsa API acarlarini elave edin."
fi

if [ ! -f "frontend/node_modules/next/package.json" ]; then
    echo "[BILGI] Frontend asılılıqları quraşdırılır..."
    (cd frontend && npm ci)
fi

if command -v ollama >/dev/null 2>&1; then
    OLLAMA_LISTENING=false
    if command -v ss >/dev/null 2>&1 && ss -ltn 2>/dev/null | grep -q ':11434'; then
        OLLAMA_LISTENING=true
    elif command -v netstat >/dev/null 2>&1 && netstat -ltn 2>/dev/null | grep -q ':11434'; then
        OLLAMA_LISTENING=true
    fi
    if [ "$OLLAMA_LISTENING" = false ]; then
        echo "[BILGI] Ollama ise salinir..."
        nohup ollama serve >/dev/null 2>&1 &
    fi
fi

if [ -f ".env" ]; then
    TELEGRAM_BOT_TOKEN="$(sed -n 's/^TELEGRAM_BOT_TOKEN=//p' .env | tail -n 1)"
    if [ -n "$TELEGRAM_BOT_TOKEN" ] && [ -f "telegram_bot.py" ]; then
        echo "[BILGI] Telegram botu ise salinir..."
        nohup "$VENV_PY" telegram_bot.py >/dev/null 2>&1 &
    fi
fi

"$VENV_PY" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!
BROWSER_PID=""

cleanup() {
    if [ -n "$BROWSER_PID" ]; then
        kill "$BROWSER_PID" 2>/dev/null || true
        wait "$BROWSER_PID" 2>/dev/null || true
    fi
    kill "$BACKEND_PID" 2>/dev/null || true
    wait "$BACKEND_PID" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo
echo "[BILGI] Backend: http://127.0.0.1:8000"
echo "[BILGI] Frontend: http://localhost:3000"

open_browser_when_ready() {
    if command -v curl >/dev/null 2>&1; then
        for ((attempt = 0; attempt < 60; attempt++)); do
            if curl --silent --fail http://localhost:3000 >/dev/null; then
                if command -v xdg-open >/dev/null 2>&1; then
                    xdg-open http://localhost:3000 >/dev/null 2>&1 &
                elif command -v open >/dev/null 2>&1; then
                    open http://localhost:3000 >/dev/null 2>&1 &
                fi
                break
            fi
            sleep 1
        done
    else
        sleep 5
        if command -v xdg-open >/dev/null 2>&1; then
            xdg-open http://localhost:3000 >/dev/null 2>&1 &
        elif command -v open >/dev/null 2>&1; then
            open http://localhost:3000 >/dev/null 2>&1 &
        fi
    fi
}

open_browser_when_ready &
BROWSER_PID=$!
(cd frontend && npm run dev -- --port 3000)
