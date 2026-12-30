#!/bin/bash
# HydraKit Remote Screen for the Sovol M1D. Run on the printer, as sovol, from
# ~/hydrakit-remotescreen. HydraKit runs it too. Safe to run again.
# Adds one systemd unit and one settings file. Nothing of Sovol's is changed,
# and neither Klipper nor Moonraker is restarted.
set -e
DIR=$(cd "$(dirname "$0")" && pwd -P)
UNIT=hydrakit-remotescreen.service
CFG=/home/sovol/printer_data/config/remote_screen.cfg
OLD_UNIT=m1d-remote-screen.service
OLD_CFG=/home/sovol/remote-screen/remote_screen.cfg

[ "$DIR" = /home/sovol/hydrakit-remotescreen ] || {
    echo "Clone this to /home/sovol/hydrakit-remotescreen (it is at $DIR)" >&2; exit 1; }

# The copy from before HydraKit had it: same port, so it has to go first.
if [ -f "/etc/systemd/system/$OLD_UNIT" ]; then
    echo "Replacing the older m1d-remote-screen; its settings are kept"
    sudo systemctl disable --now "$OLD_UNIT" 2>/dev/null || true
    sudo rm -f "/etc/systemd/system/$OLD_UNIT"
    if [ -f "$OLD_CFG" ] && [ ! -e "$CFG" ]; then cp "$OLD_CFG" "$CFG"; fi
fi
[ -e "$CFG" ] || cp "$DIR/remote_screen.cfg" "$CFG"

sudo cp "$DIR/$UNIT" "/etc/systemd/system/$UNIT"
sudo systemctl daemon-reload
sudo systemctl enable "$UNIT" >/dev/null 2>&1
sudo systemctl restart "$UNIT"
PORT=$(sed -n 's/^port:[ ]*\([0-9]*\).*/\1/p' "$CFG")
PORT=${PORT:-8092}
# It answers, or it has stopped itself for HelixScreen
for _ in $(seq 20); do
    sleep 1
    curl -s -m 5 -o /dev/null "http://127.0.0.1:$PORT/" && break
    [ "$(systemctl is-active "$UNIT")" = inactive ] && break
done
if [ -s /home/sovol/helixscreen/bin/helix-screen ] && [ -e /etc/systemd/system/helixscreen.service ]; then
    echo "HelixScreen is installed and shares the screen itself, so Remote Screen stays off."
elif curl -s -m 5 -o /dev/null "http://127.0.0.1:$PORT/"; then
    IP=$(hostname -I 2>/dev/null | awk '{print $1}')
    echo "Remote Screen is running: http://${IP:-<printer>}:${PORT}/"
    if ! grep -qi '^taps:[ ]*on' "$CFG"; then
        echo "View only. For taps, set 'taps: on' in remote_screen.cfg"
    fi
else
    echo "Remote Screen did not start:" >&2
    sudo journalctl -u "$UNIT" -n 15 --no-pager >&2
    exit 1
fi
