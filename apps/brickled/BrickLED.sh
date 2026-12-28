#!/bin/bash
# BrickLED for Ports (Trimui Brick / Knulli).
cd /userdata/system/apps/brickled || exit 1
exec python3 /userdata/system/apps/brickled/brickled.py \
  >> /userdata/system/apps/brickled/brickled.log 2>&1
