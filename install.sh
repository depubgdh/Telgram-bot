#!/data/data/com.termux/files/usr/bin/bash
# Termux'ga bir marta o'rnatish:  bash install.sh
set -e
cd "$(dirname "$0")"
echo "== Termux paketlari o'rnatilmoqda =="
pkg update -y && pkg upgrade -y
pkg install -y python clang make libffi openssl cloudflared
echo "== Python kutubxonalari o'rnatilmoqda (birinchi marta 5-15 daqiqa) =="
pip install --extra-index-url https://termux-user-repository.github.io/pypi/ -r requirements.txt
[ -f .env ] || cp .env.example .env
chmod +x start.sh
echo
echo "✅ Tayyor! Endi:  nano .env   (BOT_TOKEN va boshqalarni yozing), so'ng:  ./start.sh"
