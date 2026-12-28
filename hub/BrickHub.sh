#!/bin/bash
# BrickHub for Ports (Trimui Brick / Knulli).
cd /userdata/system/apps/brickhub || exit 1
exec python3 /userdata/system/apps/brickhub/brickhub.py \
  >> /userdata/system/apps/brickhub/brickhub.log 2>&1
