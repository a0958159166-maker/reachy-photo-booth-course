# 共用設定，其他腳本用 source 載入
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1

ok()   { echo "   ✅ $1"; }
warn() { echo "   ⚠️  $1"; }
fail() { echo "   ❌ $1"; exit 1; }

# docker compose：帳號還沒套用 docker 群組時自動用 sg 包起來
if docker info > /dev/null 2>&1; then
  dc() { docker compose "$@"; }
  dk() { docker "$@"; }
else
  dc() { sg docker -c "cd '$ROOT' && docker compose $(printf '%q ' "$@")"; }
  dk() { sg docker -c "docker $(printf '%q ' "$@")"; }
fi

# 讀 .env（給腳本自己用；compose 本來就會讀）
if [ -f "$ROOT/.env" ]; then
  set -a; . "$ROOT/.env"; set +a
fi
BOOTH_MODE="${BOOTH_MODE:-local}"
