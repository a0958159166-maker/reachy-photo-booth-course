#!/usr/bin/env bash
# 看所有服務狀態
. "$(dirname "$0")/_common.sh"
dc ps --format 'table {{.Name}}\t{{.Status}}'
echo
[ -f "$ROOT/data/qr_host.txt" ] && echo "QR code 網址：$(cat "$ROOT/data/qr_host.txt")"
echo
free -h | awk 'NR<=2'
