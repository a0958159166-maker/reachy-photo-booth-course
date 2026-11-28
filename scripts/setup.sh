#!/usr/bin/env bash
# 第一次安裝：檢查環境、登入 NGC、建置映像檔、下載模型、產生風格 API Key、設定快捷指令
# 用法：./scripts/setup.sh
. "$(dirname "$0")/_common.sh"

echo "[1/7] 檢查環境"
docker info > /dev/null 2>&1 || sg docker -c "docker info" > /dev/null 2>&1 \
  || fail "這個帳號不能用 docker：請管理員執行 sudo usermod -aG docker $USER，重新登入後再跑"
ok "docker 可以用"
command -v nvidia-smi > /dev/null && ok "有 NVIDIA GPU" || warn "找不到 nvidia-smi"
[ "$(uname -m)" = "aarch64" ] || warn "這不是 ARM 架構，這個 repo 是為 DGX Spark 做的"
free_gb=$(df -BG --output=avail "$ROOT" | tail -1 | tr -dc '0-9')
[ "${free_gb:-0}" -ge 200 ] && ok "硬碟剩 ${free_gb} GB" || warn "硬碟只剩 ${free_gb} GB，全部裝完大約要 200 GB"

echo "[2/7] 檢查 .env 和展示環境"
if [ ! -f .env ]; then
  cp .env.example .env
  ok "已建立 .env"
fi
# 金鑰沒填就直接在這裡問，不用自己開 nano
ask_key() {
  local name="$1" prefix="$2" label="$3" val
  val=$(grep "^$name=" .env | head -1 | cut -d= -f2-)
  case "$val" in ""|"${prefix}FIXME") ;; *) return 0 ;; esac
  [ -t 0 ] || fail ".env 的 $name 還沒填（nano .env）"
  while true; do
    read -rsp "   👉 貼上 $label（$prefix 開頭，畫面不會顯示，貼完按 Enter）：" val; echo
    val=$(printf '%s' "$val" | tr -d '[:space:]')
    case "$val" in "$prefix"*) break ;; *) warn "看起來不是 $prefix 開頭，再貼一次" ;; esac
  done
  if grep -q "^$name=" .env; then sed -i "s|^$name=.*|$name=$val|" .env; else echo "$name=$val" >> .env; fi
  ok "$name 已存進 .env"
}
ask_key NVIDIA_API_KEY nvapi- "NVIDIA API Key"
ask_key HF_TOKEN hf_ "Hugging Face token"
. ./.env
ok "金鑰已填"
# 照片分享（QR code）要用這台 DGX 的區網 IP
ip=$(hostname -I | awk '{print $1}')
if grep -q '^EXTERNAL_MINIO_BASE_URL=127.0.0.1' .env && [ -n "$ip" ]; then
  sed -i "s|^EXTERNAL_MINIO_BASE_URL=.*|EXTERNAL_MINIO_BASE_URL=${ip}:9010|" .env
  ok "照片分享位址設為 ${ip}:9010"
fi
# 全螢幕畫面要顯示中文字幕，DGX 上要有思源黑體（Noto Sans CJK），字幕才好看
if fc-list 2>/dev/null | grep -qi "Noto Sans CJK"; then
  ok "中文字型已就緒"
else
  echo "   安裝中文字型（可能會問 sudo 密碼）…"
  { sudo apt-get install -y fonts-noto-cjk > /dev/null 2>&1 \
      || { sudo apt-get update > /dev/null 2>&1 && sudo apt-get install -y fonts-noto-cjk > /dev/null 2>&1; }; } \
    && ok "已安裝中文字型" \
    || warn "中文字型裝不起來，畫面上的中文可能變方框：sudo apt install fonts-noto-cjk"
fi
# QR code 要讓手機用 4G 也能掃，需要 cloudflared（SHARE_QR=cloudflare 時）
if [ "${SHARE_QR:-lan}" = "cloudflare" ]; then
  if command -v cloudflared > /dev/null; then
    ok "cloudflared 已安裝"
  else
    echo "   安裝 cloudflared（可能會問 sudo 密碼）…"
    curl -fsSL -o /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64.deb \
      && sudo dpkg -i /tmp/cloudflared.deb > /dev/null 2>&1 \
      && ok "已安裝 cloudflared（QR code 用 4G 也能掃）" \
      || warn "cloudflared 裝不起來，QR code 會改用內網（手機要連同一個網路）"
  fi
fi

echo "[3/7] 登入 NVIDIA 容器倉庫"
printf '%s' "$NVIDIA_API_KEY" | dk login nvcr.io -u '$oauthtoken' --password-stdin \
  && ok "登入成功" || fail "登入失敗：確認 NVIDIA_API_KEY 正確，且帳號已在 build.nvidia.com 完成手機驗證"

echo "[4/7] 建置映像檔（第一次要很久，可以去喝杯咖啡）"
mkdir -p models/comfyui data/comfyui/input data/comfyui/output data/style-api/results
dc build || fail "建置失敗，往上看紅字"
ok "建置完成"

echo "[5/7] 下載生圖模型（約 40～60 GB）"
WF="${COMFYUI_WORKFLOW:-workflows/example_qwen_image_edit_2511.json}"
dc run --rm --no-deps -v "$ROOT/style-api/workflows:/wf:ro" comfyui \
  python /opt/download_models.py "/wf/$(basename "$WF")" \
  || warn "有模型沒下載到，照上面的提示補齊後再跑一次 setup.sh"

echo "[6/7] 產生拍照亭專用的風格 API Key"
if [ -z "${STYLE_API_KEY:-}" ]; then
  out=$(dc run --rm --no-deps style-api python manage_keys.py create photo-booth 2>&1)
  key=$(printf '%s' "$out" | grep -oE 'sk_style_[A-Za-z0-9_-]+' | head -1)
  if [ -n "$key" ]; then
    sed -i "s|^STYLE_API_KEY=.*|STYLE_API_KEY=${key}|" .env
    ok "已產生 Key 並寫進 .env"
  else
    echo "$out"
    warn "沒抓到 Key，請手動執行：docker compose run --rm style-api python manage_keys.py create photo-booth，再把 Key 填進 .env 的 STYLE_API_KEY"
  fi
else
  ok ".env 已經有 STYLE_API_KEY"
fi

echo "[7/7] 設定快捷指令"
sed -i '/^alias booth-/d' ~/.bashrc
for c in start reset stop status; do
  echo "alias booth-$c='$ROOT/scripts/booth-$c.sh'" >> ~/.bashrc
done
echo "alias booth-kiosk='$ROOT/scripts/kiosk.sh'" >> ~/.bashrc
ok "已加入 booth-start / booth-reset / booth-stop / booth-status / booth-kiosk"

echo
echo "🎉 安裝完成！執行 source ~/.bashrc，然後 booth-start"
