#!/bin/bash
# Removes HydraKit Remote Screen from a Sovol M1D. Run on the printer, as sovol.
DIR=$(cd "$(dirname "$0")" && pwd -P)
UNIT=hydrakit-remotescreen.service
CFG=/home/sovol/printer_data/config/remote_screen.cfg
sudo systemctl disable --now "$UNIT" 2>/dev/null
sudo rm -f "/etc/systemd/system/$UNIT"
sudo systemctl daemon-reload
python3 "$DIR/remote_screen.py" --config "$CFG" --remove-link
# Settings the owner changed are kept.
if cmp -s "$DIR/remote_screen.cfg" "$CFG"; then rm -f "$CFG"; fi
echo "Remote Screen removed."
