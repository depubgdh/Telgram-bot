#!/data/data/com.termux/files/usr/bin/bash
# Bot + Mini App ni ishga tushirish:  ./start.sh   (to'xtatish: Ctrl+C)
cd "$(dirname "$0")"
termux-wake-lock 2>/dev/null || true
PORT=$(grep -E '^PORT=' .env 2>/dev/null | cut -d= -f2); PORT=${PORT:-8000}
FIXED=$(grep -E '^WEBAPP_URL=' .env 2>/dev/null | cut -d= -f2-)

if [ -z "$FIXED" ]; then
  echo "== Mini App uchun Cloudflare tunnel ochilmoqda =="
  pkill -f "cloudflared tunnel" 2>/dev/null
  rm -f tunnel.log
  cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:$PORT" > tunnel.log 2>&1 &
  URL=""
  for i in $(seq 1 40); do
    URL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' tunnel.log | head -1)
    [ -n "$URL" ] && break
    sleep 1
  done
  if [ -n "$URL" ]; then
    export WEBAPP_URL="$URL"
    echo "✅ Mini App manzili: $URL"
  else
    echo "⚠️ Tunnel ulanmadi (tunnel.log ni ko'ring). Bot ishlaydi, Mini App tugmasi ko'rinmaydi."
  fi
fi

trap 'pkill -f "cloudflared tunnel" 2>/dev/null; exit 0' INT TERM
while true; do
  python main.py
  echo "Bot to'xtadi — 5 soniyadan keyin qayta ishga tushadi (chiqish: Ctrl+C)"
  sleep 5
done
