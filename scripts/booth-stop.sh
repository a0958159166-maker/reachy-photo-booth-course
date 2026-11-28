#!/usr/bin/env bash
# 關閉拍照亭（含 ComfyUI 和風格 API）
. "$(dirname "$0")/_common.sh"
echo "關閉拍照亭…"
dc down > /dev/null 2>&1
pkill -f "$ROOT/scripts/relay.py" 2>/dev/null
pkill -f "cloudflared tunnel --url http://127.0.0.1:9010" 2>/dev/null
ok "全部關閉了"
[ "$BOOTH_MODE" = "remote" ] && echo "   筆電那邊的兩個視窗按 Ctrl+C 關掉即可"
