#!/usr/bin/env bash
# Set up the e-ink flight tracker on Raspberry Pi OS (Trixie, 64-bit).
# Run from the repo root as your normal user (not root):
#
#   ./deploy/install.sh
#
# Safe to run again (e.g. after a git pull): each step skips what's done.
# It installs the apt packages, enables SPI, creates ./venv, installs the
# Python packages, copies config.example.py to config.py if there's none, and
# installs and enables the systemd service (without starting it).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="$(id -un)"
SERVICE=flight-tracker

if [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user, not root (it uses sudo where needed)." >&2
    exit 1
fi
cd "$REPO"

echo "== apt packages"
sudo apt-get update
sudo apt-get install -y git python3-venv python3-pip \
    python3-spidev python3-gpiozero python3-lgpio libraqm0

echo "== SPI and GPIO access"
if command -v raspi-config >/dev/null; then
    sudo raspi-config nonint do_spi 0  # 0 = enable
fi
sudo usermod -aG spi,gpio "$USER_NAME"

echo "== virtualenv (./venv, with the apt GPIO packages visible)"
if [ ! -x venv/bin/python ]; then
    python3 -m venv --system-site-packages venv
fi
venv/bin/pip install -r requirements.txt

echo "== config.py"
if [ ! -e config.py ]; then
    cp config.example.py config.py
    echo "Created config.py from config.example.py: edit it for your location."
else
    echo "config.py exists; left alone."
fi

echo "== systemd service"
sed -e "s|^User=pi$|User=$USER_NAME|" \
    -e "s|/home/pi/overhead-flight-tracker|$REPO|g" \
    deploy/$SERVICE.service | sudo tee /etc/systemd/system/$SERVICE.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable $SERVICE

cat <<DONE

Done. Next:
  1. Edit config.py (location, units, ...).
  2. Reboot, so SPI and the new groups take effect: sudo reboot
     The service starts at boot. Logs: journalctl -u $SERVICE -f
  To test the panel on its own, stop the service first:
     sudo systemctl stop $SERVICE && venv/bin/python -m eink.hwtest
  Optional, for a Pi on someone's home network: ./deploy/harden.sh
  (read the 'Harden' section of the README first: it blocks LAN SSH).
DONE
