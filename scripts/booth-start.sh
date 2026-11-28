#!/usr/bin/env bash
# 一鍵啟動拍照亭
# 用法：booth-start            依 .env 的 BOOTH_MODE 啟動
#       booth-start --kiosk    啟動完順便在這台 DGX 開全螢幕面板（本機模式用）
. "$(dirname "$0")/_common.sh"

echo "[1/6] 鏡頭（${BOOTH_MODE} 模式）"
if [ "$BOOTH_MODE" = "remote" ]; then
  pkill -f "$ROOT/scripts/relay.py" 2>/dev/null
  nohup python3 "$ROOT/scripts/relay.py" > "$ROOT/data/relay.log" 2>&1 &
  sleep 1
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 http://127.0.0.1:14748/video)
  if [ "$code" = "200" ]; then ok "收到筆電鏡頭畫面"
  elif ss -ltn | grep -q ':14747 '; then warn "通道有開但沒畫面：舊通道卡住或筆電的 CAMERA 視窗關了"
  else warn "沒有通道：筆電先雙擊 laptop/start_booth.bat"
  fi
else
  if ls /dev/video* > /dev/null 2>&1; then ok "找到攝影機：$(ls /dev/video* | tr '\n' ' ')"
  else warn "找不到 USB 攝影機，插上後執行 booth-reset"
  fi
fi

echo "[2/6] 照片分享（QR code：${SHARE_QR:-lan} 模式）"
# DGX 螢幕上的照片一律走內網，快又不受會場網路影響；QR code 才看 SHARE_QR 決定走哪裡
mkdir -p "$ROOT/data"
lan_ip=$(hostname -I | awk '{print $1}')
# 寫回 .env，這樣之後手動 docker compose 也會用同一組網址
set_env() {
  if grep -q "^$1=" "$ROOT/.env"; then sed -i "s|^$1=.*|$1=$2|" "$ROOT/.env"
  else echo "$1=$2" >> "$ROOT/.env"; fi
  export "$1=$2"
}
set_env SCREEN_MINIO_HOST "${lan_ip}:9010"
EXTERNAL_MINIO_BASE_URL="${lan_ip}:9010"
CF_PATTERN="cloudflared tunnel --url http://127.0.0.1:9010"
pkill -f "$CF_PATTERN" 2>/dev/null
for i in $(seq 1 10); do pgrep -f "$CF_PATTERN" > /dev/null || break; sleep 0.5; done
rm -f "$ROOT/data/cloudflared.log"
if [ "${SHARE_QR:-lan}" = "cloudflare" ]; then
  if ! command -v cloudflared > /dev/null; then
    warn "沒裝 cloudflared，QR code 先用內網。安裝方法看 README「QR code 用 4G 也能掃」"
  else
    nohup $CF_PATTERN --protocol http2 > "$ROOT/data/cloudflared.log" 2>&1 &
    host=""
    for i in $(seq 1 30); do
      host=$(grep -aoE '[a-z0-9-]+\.trycloudflare\.com' "$ROOT/data/cloudflared.log" | head -1)
      [ -n "$host" ] && break
      sleep 1
    done
    # 網址拿到後，等通道真的接上 Cloudflare（log 出現 Registered tunnel connection）
    # 註：這時候拍照亭的服務還沒開，所以不能用連線測試來判斷，否則會被當成失敗
    reachable=""
    if [ -n "$host" ]; then
      for i in $(seq 1 30); do
        grep -aq "Registered tunnel connection" "$ROOT/data/cloudflared.log" && { reachable=1; break; }
        sleep 1
      done
    fi
    if [ -n "$reachable" ]; then
      EXTERNAL_MINIO_BASE_URL="$host"
      ok "QR code 用公開網址：$host（手機用 4G 也能掃）"
    else
      pkill -f "$CF_PATTERN" 2>/dev/null
      warn "公開通道開不起來（會場可能沒網路），QR code 改用內網：手機要連跟 DGX 同一個網路才掃得到"
    fi
  fi
fi
[ "$EXTERNAL_MINIO_BASE_URL" = "${lan_ip}:9010" ] && ok "QR code 用內網：${lan_ip}:9010（手機要連同一個網路）"
set_env EXTERNAL_MINIO_BASE_URL "$EXTERNAL_MINIO_BASE_URL"
echo "$EXTERNAL_MINIO_BASE_URL" > "$ROOT/data/qr_host.txt"

echo "[3/6] 啟動拍照亭服務（第一次要 2～3 分鐘）"
# 記憶體不夠時，先請 ComfyUI 把模型清出記憶體，讓語音和語言模型先載入（服務不會停，下次生圖會自動重新載入）
avail=$(free -g | awk '/^Mem:/{print $7}')
if [ "${avail:-0}" -lt 40 ]; then
  if curl -s -m 10 -X POST http://127.0.0.1:8188/free -H "Content-Type: application/json" \
       -d '{"unload_models":true,"free_memory":true}' > /dev/null 2>&1; then
    sleep 5
    ok "記憶體只剩 ${avail} GB，已請 ComfyUI 先釋放模型 → 現在可用 $(free -g | awk '/^Mem:/{print $7}') GB"
  else
    warn "記憶體只剩 ${avail} GB，ComfyUI 沒回應，沒辦法自動釋放"
  fi
fi
core=$(dc config --services | grep -vxE 'comfyui|style-api|image-generator|redpanda-console' | tr '\n' ' ')
dc up -d $core > "$ROOT/data/compose-up.log" 2>&1 || warn "有服務還在暖機（第一次開很正常），繼續等…"
# 生圖改用風格 API，原本的 FLUX 用不到；留著會吃光記憶體，害 Reachy 說不出話
dc stop image-generator > /dev/null 2>&1
for i in $(seq 1 720); do
  s=$(dc ps --format '{{.Name}}={{.Status}}')
  if echo "$s" | grep -q '^llm=.*(healthy)' && echo "$s" | grep -q '^riva=.*(healthy)'; then
    echo; ok "語言模型和語音辨識準備好了"; break
  fi
  [ "$i" = 720 ] && { echo; warn "等了 60 分鐘還沒好，用 booth-status 看狀態"; }
  printf "   ⏳ 等待中…（%s 秒）\r" $((i * 5)); sleep 5
done

dc up -d $core > "$ROOT/data/compose-up.log" 2>&1 || fail "啟動失敗，看 data/compose-up.log 最後幾行"
echo "[4/6] 啟動生圖（ComfyUI＋風格 API）"
if [ "${STYLE_API_URL:-http://style-api:8100}" = "http://style-api:8100" ]; then dc up -d comfyui style-api > /dev/null 2>&1; API_CHECK="http://127.0.0.1:${STYLE_API_PORT:-8100}"; else ok "用這台機器現有的風格 API"; API_CHECK="${STYLE_API_URL/host.docker.internal/127.0.0.1}"; fi
for i in $(seq 1 36); do
  curl -sf --max-time 3 "$API_CHECK/v1/styles" > /dev/null && break
  printf "   ⏳ 等待風格 API…（%s 秒）\r" $((i * 5)); sleep 5
done
echo
curl -sf --max-time 3 "$API_CHECK/v1/styles" > /dev/null \
  && ok "風格 API 運作中" || warn "風格 API 沒回應，看 docker compose logs style-api"

echo "[5/6] 檢查記憶體"
avail=$(free -g | awk '/^Mem:/{print $7}')
[ "${avail:-0}" -lt 15 ] && warn "可用記憶體只剩 ${avail} GB，Reachy 可能說不出話（nvidia-smi 看看誰在吃）" \
  || ok "可用記憶體 ${avail} GB"

echo "[6/6] 重置互動流程"
"$ROOT/scripts/booth-reset.sh" | sed '1d'

echo
echo "👉 操作面板：http://$(hostname -I | awk '{print $1}'):8888/booth"
echo "   （在這台 DGX 上就開 http://127.0.0.1:8888/booth）"
[ "${1:-}" = "--kiosk" ] && "$ROOT/scripts/kiosk.sh"
