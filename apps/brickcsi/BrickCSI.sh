#!/bin/sh
# BrickCSI for Ports (Trimui Brick / Knulli).
# The app directory sits next to this script; on the Brick it is
# deployed as Ports/BrickCSI/ with this script at Ports/BrickCSI.sh
# or inside the folder, depending on the Ports layout in use.
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$DIR/brickcsi.py" ]; then
  APP="$DIR"
elif [ -f "$DIR/BrickCSI/brickcsi.py" ]; then
  APP="$DIR/BrickCSI"
else
  APP="$DIR"
fi
cd "$APP" || exit 1
# pyusb lives in the app-local lib/ on the Brick (BrickMesh style);
# harmless when the directory does not exist.
export PYTHONPATH="$APP/lib:$APP:$PYTHONPATH"
exec python3 "$APP/brickcsi.py"
