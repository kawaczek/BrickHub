#!/bin/sh
# BrickRF for Ports (Trimui Brick / Knulli).
# The app directory sits next to this script; on the Brick it is
# deployed as Ports/BrickRF/ with this script at Ports/BrickRF.sh
# or inside the folder, depending on the Ports layout in use.
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$DIR/brickrf.py" ]; then
  APP="$DIR"
elif [ -f "$DIR/BrickRF/brickrf.py" ]; then
  APP="$DIR/BrickRF"
else
  APP="$DIR"
fi
cd "$APP" || exit 1
# pyusb lives in the app-local lib/ on the Brick (BrickMesh style);
# harmless when the directory does not exist.
export PYTHONPATH="$APP/lib:$APP:$PYTHONPATH"
exec python3 "$APP/brickrf.py"
