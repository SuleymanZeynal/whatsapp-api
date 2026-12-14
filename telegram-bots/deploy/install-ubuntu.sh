#!/usr/bin/env bash
# Ubuntu 22.04 / 24.04: Telegram botları + web panel — bir əmrlə quraşdırma.
#   cd whatsapp-api/telegram-bots && bash deploy/install-ubuntu.sh
# Nə edir: lazımi proqramlar (Python, FFmpeg, Tesseract OCR, Deno), Python mühiti (venv),
# və "telegram-bots" systemd xidməti — panel 24 saat işləyir, server yenidən başlayanda özü açılır,
# paneldən başladılmış botlar da onunla birlikdə açılır.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # telegram-bots qovluğu
RUN_USER="${SUDO_USER:-$(id -un)}"
PORT="${PANEL_PORT:-8080}"

echo "▶ Proqramlar quraşdırılır…"
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv python3-pip ffmpeg \
  tesseract-ocr tesseract-ocr-aze tesseract-ocr-eng unzip curl

# YouTube JavaScript "tapmacası" üçün (yoxdursa bəzi videolar yüklənmir)
if ! command -v deno >/dev/null 2>&1; then
  echo "▶ Deno quraşdırılır…"
  case "$(uname -m)" in
    x86_64) target=x86_64-unknown-linux-gnu ;;
    aarch64|arm64) target=aarch64-unknown-linux-gnu ;;
    *) target="" ;;
  esac
  if [ -n "$target" ]; then
    tmp="$(mktemp -d)"
    if curl -fsSL -o "$tmp/deno.zip" "https://github.com/denoland/deno/releases/latest/download/deno-$target.zip"; then
      sudo unzip -o -q "$tmp/deno.zip" -d /usr/local/bin
    else
      echo "⚠️  Deno yüklənmədi — YouTube-un bəzi videoları alınmaya bilər (sonra əl ilə quraşdır)."
    fi
    rm -rf "$tmp"
  fi
fi

echo "▶ Python mühiti (venv) hazırlanır…"
python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -q --upgrade pip
"$DIR/venv/bin/pip" install -q -r "$DIR/requirements.txt"
sudo chown -R "$RUN_USER": "$DIR"

if [ "${SKIP_SERVICE:-0}" = "1" ]; then
  echo "✅ Hazırdır (xidmət qurulmadı). Əl ilə: cd $DIR && venv/bin/python -m web.app"
  exit 0
fi

echo "▶ systemd xidməti yaradılır…"
sudo tee /etc/systemd/system/telegram-bots.service >/dev/null <<UNIT
[Unit]
Description=Telegram botları + web panel
After=network-online.target
Wants=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$DIR
Environment=PANEL_PORT=$PORT
Environment=PYTHONUNBUFFERED=1
ExecStart=$DIR/venv/bin/python -m web.app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now telegram-bots

if command -v ufw >/dev/null 2>&1 && sudo ufw status | grep -q "Status: active"; then
  sudo ufw allow "$PORT/tcp" >/dev/null
fi

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo
echo "✅ Hazırdır! Panel: http://${IP:-SERVER_IP}:$PORT"
echo "   1) Paneli aç, giriş şifrəsini təyin et"
echo "   2) Tənzimləmələr → token-ləri yaz → botları «Başlat»"
echo "   Loglar: journalctl -u telegram-bots -f    Yenidən başlat: sudo systemctl restart telegram-bots"
