#!/bin/sh
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$DIR/brickterm.py" ]; then APP="$DIR"; else APP="$DIR/BrickTerm"; fi
cd "$APP" || exit 1
exec python3 "$APP/brickterm.py"
