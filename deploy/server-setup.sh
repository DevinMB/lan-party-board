#!/bin/bash
# Bare-metal systemd setup for OMACON LAN Hub on Proxmox (x86_64) OR Raspberry Pi 4B/5 (64-bit ARM64).
# Installs Python/uv AND builds the required Bend + HVM2 immutable constitutional judge.
# Run: sudo bash deploy/server-setup.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo: sudo bash $0"; exit 1; }

ARCH="$(uname -m)"
if [ "$ARCH" != "x86_64" ] && [ "$ARCH" != "aarch64" ]; then
  echo "ERROR: Unsupported architecture '$ARCH'. Bend + HVM2 requires 64-bit Linux (x86_64 or Raspberry Pi 64-bit OS aarch64)."
  exit 1
fi

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="${SUDO_USER:-$(logname 2>/dev/null || echo root)}"
PORT="${PORT:-8080}"

echo "==> Installing system dependencies (Python 3, build tools, curl)"
apt-get update
apt-get install -y --no-install-recommends python3 python3-venv curl ca-certificates build-essential pkg-config

if ! command -v uv >/dev/null 2>&1; then
  echo "==> Installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
fi

# Install required Bend + HVM2 binaries into /usr/local/bin
if [ ! -x /usr/local/bin/bend ] || [ ! -x /usr/local/bin/hvm ]; then
  echo "==> Installing Rust toolchain & compiling Bend + HVM2 ($ARCH) — this takes a few minutes on Pi 4B"
  if ! sudo -u "$RUN_USER" bash -lc 'command -v cargo >/dev/null 2>&1'; then
    sudo -u "$RUN_USER" bash -lc 'curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal'
  fi
  sudo -u "$RUN_USER" bash -lc 'source "$HOME/.cargo/env" && cargo install bend-lang hvm --locked'
  USER_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
  install -m 0755 "$USER_HOME/.cargo/bin/bend" /usr/local/bin/bend
  install -m 0755 "$USER_HOME/.cargo/bin/hvm" /usr/local/bin/hvm
fi

echo "==> Verifying immutable Bend constitutional judge"
/usr/local/bin/bend --version
/usr/local/bin/bend --hvm-bin /usr/local/bin/hvm run-rs "$APP_DIR/laws/wallboard_laws.bend"

echo "==> Syncing Python virtual environment in $APP_DIR"
mkdir -p "$APP_DIR/data"
chown -R "$RUN_USER:$RUN_USER" "$APP_DIR"
sudo -u "$RUN_USER" bash -lc "export PATH=\"/usr/local/bin:\$HOME/.local/bin:\$PATH\"; cd '$APP_DIR' && uv sync --no-dev"

[ -f "$APP_DIR/.env" ] || cp "$APP_DIR/.env.example" "$APP_DIR/.env"

echo "==> Writing systemd service /etc/systemd/system/omacon-lan-hub.service"
cat > /etc/systemd/system/omacon-lan-hub.service <<EOF
[Unit]
Description=OMACON LAN Gaming Hub & Wallboard v2 (Bend HVM2)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$APP_DIR
Environment=BEND_BIN=/usr/local/bin/bend
Environment=HVM_BIN=/usr/local/bin/hvm
EnvironmentFile=-$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now omacon-lan-hub.service

IP=$(hostname -I | awk '{print $1}')
echo
echo "Done! OMACON LAN Hub is running with Immutable Bend (HVM2) on $ARCH:"
echo "  Player Hub:   http://$IP:$PORT/"
echo "  TV Kiosk URL: http://$IP:$PORT/?mode=tv"
echo "  Logs:         journalctl -u omacon-lan-hub -f"
