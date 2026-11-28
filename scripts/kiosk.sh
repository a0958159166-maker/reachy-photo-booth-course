#!/usr/bin/env bash
# 在這台 DGX 的螢幕上開全螢幕操作面板（記者會、展示用）
# 用法：booth-kiosk               立刻開
#       booth-kiosk --autostart   設定成登入桌面後自動開
#       booth-kiosk --no-autostart 取消自動開
. "$(dirname "$0")/_common.sh"
URL="http://127.0.0.1:8888/booth"
DESKTOP_FILE="$HOME/.config/autostart/reachy-booth.desktop"

case "${1:-}" in
  --autostart)
    mkdir -p "$(dirname "$DESKTOP_FILE")"
    cat > "$DESKTOP_FILE" << EOF
[Desktop Entry]
Type=Application
Name=Reachy Booth
Exec=bash -c "sleep 20; '$ROOT/scripts/kiosk.sh'"
X-GNOME-Autostart-enabled=true
EOF
    ok "登入桌面後會自動開全螢幕面板（記得也要先 booth-start）"; exit 0;;
  --no-autostart)
    rm -f "$DESKTOP_FILE"; ok "已取消自動開"; exit 0;;
esac

[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && export DISPLAY=:0
for b in chromium chromium-browser google-chrome; do
  if command -v "$b" > /dev/null; then
    nohup "$b" --kiosk --noerrdialogs --disable-infobars --autoplay-policy=no-user-gesture-required "$URL" > /dev/null 2>&1 &
    ok "已用 $b 開全螢幕面板（Alt+F4 關閉）"; exit 0
  fi
done
if command -v firefox > /dev/null; then
  nohup firefox --kiosk "$URL" > /dev/null 2>&1 &
  ok "已用 Firefox 開全螢幕面板（Alt+F4 關閉）"; exit 0
fi
warn "找不到瀏覽器，請手動開 $URL"
