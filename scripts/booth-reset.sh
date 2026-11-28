#!/usr/bin/env bash
# 重置互動流程：卡住、Reachy 不說話、按開始沒反應時用
. "$(dirname "$0")/_common.sh"

echo "重置互動流程…"

# 清掉訊息佇列裡殘留的舊指令（不清的話，重啟後會重播舊的 Abort 而卡住）
dk exec redpanda rpk topic delete remote_control_command tool_status > /dev/null 2>&1
ok "已清除舊指令"

# 重啟負責對話的服務（agent 卡在舊對話、TTS 出錯都靠這步恢復）
dc restart agent remote-control interaction-manager text-to-speech camera > /dev/null 2>&1

for i in $(seq 1 24); do
  dc ps --format '{{.Name}}={{.Status}}' | grep -q '^agent=.*(healthy)' && break
  printf "   ⏳ 等待 agent 準備好…（%s 秒）\r" $((i * 5)); sleep 5
done
echo

if dc logs --since 3m agent 2>/dev/null | grep -q "Loaded .* styles from style API"; then
  ok "agent 已就緒，風格清單已載入"
else
  warn "agent 沒載入風格清單，確認風格 API 有在跑：curl http://127.0.0.1:${STYLE_API_PORT:-8100}/v1/styles"
fi
echo "   👉 重新整理操作面板（F5），站到鏡頭前，按一次「開始」"
