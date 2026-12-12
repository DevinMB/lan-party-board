#!/bin/bash
# Thin Raspberry Pi TV Kiosk Client for OMACON LAN Hub v2.
# The wallboard server runs on your Proxmox host; the Pi ONLY displays the TV screen!
# Usage: sudo bash deploy/pi-kiosk-setup.sh http://192.168.10.50:8080
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo: sudo bash $0 http://<PROXMOX_SERVER_IP>:8080"; exit 1; }

SERVER_URL="${1:-}"
if [ -z "$SERVER_URL" ]; then
  echo "Usage: sudo bash $0 http://<PROXMOX_SERVER_IP>:8080"
  exit 1
fi
SERVER_URL="${SERVER_URL%/}"
TV_URL="${SERVER_URL}/?mode=tv"
U="${SUDO_USER:-pi}"

echo "==> Installing cage, Chromium, and color emoji fonts"
apt-get update
apt-get install -y --no-install-recommends cage fonts-noto-color-emoji curl
apt-get install -y --no-install-recommends chromium || apt-get install -y --no-install-recommends chromium-browser
CHROME=$(command -v chromium || command -v chromium-browser)

usermod -aG video,render,input,tty "$U"

echo "==> Creating thin kiosk service pointing to $TV_URL"
cat > /etc/systemd/system/omacon-kiosk.service <<EOF
[Unit]
Description=OMACON LAN TV Kiosk (thin client -> $SERVER_URL)
After=network-online.target systemd-user-sessions.service
Wants=network-online.target
Conflicts=getty@tty1.service

[Service]
User=$U
PAMName=login
TTYPath=/dev/tty1
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
StandardInput=tty-fail
StandardOutput=journal
StandardError=journal
UtmpIdentifier=tty1
UtmpMode=user
Environment=XDG_SESSION_TYPE=wayland
ExecStartPre=/bin/sh -c 'for i in \$(seq 90); do curl -sf -o /dev/null "$SERVER_URL/api/health" && exit 0; sleep 2; done; exit 0'
ExecStart=/usr/bin/cage -d -s -- $CHROME --kiosk --noerrdialogs --disable-infobars --incognito \\
  --no-first-run --ozone-platform=wayland --password-store=basic --disable-session-crashed-bubble \\
  --disable-features=Translate --check-for-update-interval=31536000 --overscroll-history-navigation=0 \\
  "$TV_URL"
Restart=always
RestartSec=3

[Install]
WantedBy=graphical.target
EOF

echo "==> Disabling console blanking"
CMDLINE=/boot/firmware/cmdline.txt
[ -f "$CMDLINE" ] || CMDLINE=/boot/cmdline.txt
if [ -f "$CMDLINE" ] && ! grep -q consoleblank=0 "$CMDLINE"; then
  sed -i '1 s/$/ consoleblank=0/' "$CMDLINE"
fi

systemctl daemon-reload
systemctl set-default graphical.target
systemctl enable omacon-kiosk.service
systemctl restart omacon-kiosk.service || true

echo
echo "Done! Raspberry Pi TV kiosk now displays: $TV_URL"
echo "Restart anytime with: sudo systemctl restart omacon-kiosk"
