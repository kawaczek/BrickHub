#!/bin/bash
# BrickArchive for Ports (Trimui Brick / Knulli).
cd /userdata/system/apps/brickarchive || exit 1
exec python3 /userdata/system/apps/brickarchive/brickarchive.py \
  >> /userdata/system/apps/brickarchive/brickarchive.log 2>&1
