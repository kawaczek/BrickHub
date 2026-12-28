#!/bin/sh
# ==============================================================================
# BrickGPS Launcher for TrimUI Brick (Knulli)
# ==============================================================================

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR" || exit 1

LOG_FILE="$APP_DIR/brickgps.log"
echo "=== Starting BrickGPS $(date) ===" > "$LOG_FILE"

export LD_LIBRARY_PATH="$APP_DIR/lib:$LD_LIBRARY_PATH"
export PYTHONPATH="$APP_DIR:/userdata/system/apps/BrickMesh/lib:$PYTHONPATH"

exec python3 "$APP_DIR/brickgps.py" >> "$LOG_FILE" 2>&1
EXIT_CODE=$?
echo "=== BrickGPS exited with code $EXIT_CODE at $(date) ===" >> "$LOG_FILE"
exit $EXIT_CODE
