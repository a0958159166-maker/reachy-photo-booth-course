"""
API Key 管理工具（在伺服器上執行）

  python manage_keys.py create "客戶A"              建立一把 Key（每日額度預設 100 張）
  python manage_keys.py create "客戶B" --quota 500  建立一把 Key，每日 500 張
  python manage_keys.py list                         列出所有 Key 跟今天用量
  python manage_keys.py disable <key_id>             停用（立即生效，不用重啟服務）
  python manage_keys.py enable <key_id>              重新啟用
  python manage_keys.py quota <key_id> 300           修改每日額度

Key 的明碼只會在 create 當下顯示一次，請直接複製給對方；之後系統裡只存雜湊值，
忘記了只能停用舊的、重新建一把。
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from keystore import KeyStore, UsageTracker  # noqa: E402

KEYS_FILE = os.environ.get("API_KEYS_FILE", os.path.join(HERE, "api_keys.json"))
USAGE_FILE = os.environ.get("USAGE_LOG_FILE", os.path.join(HERE, "usage.jsonl"))


def main():
    parser = argparse.ArgumentParser(description="風格轉換 API 的 Key 管理工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("create", help="建立新的 API Key")
    p.add_argument("name", help="這把 Key 是給誰用的（例如客戶名稱）")
    p.add_argument("--quota", type=int, default=100, help="每日額度（張），預設 100")

    sub.add_parser("list", help="列出所有 Key")

    for cmd in ("disable", "enable"):
        p = sub.add_parser(cmd)
        p.add_argument("key_id")

    p = sub.add_parser("quota", help="修改每日額度")
    p.add_argument("key_id")
    p.add_argument("quota", type=int)

    args = parser.parse_args()
    store = KeyStore(KEYS_FILE)

    if args.cmd == "create":
        raw = store.create(args.name, args.quota)
        print("\n已建立新的 API Key（只會顯示這一次，請立刻複製給對方）：\n")
        print(f"    {raw}\n")
        print(f"使用者：{args.name}｜每日額度：{args.quota} 張\n")

    elif args.cmd == "list":
        tracker = UsageTracker(USAGE_FILE, rate_limit_per_min=10**9)
        rows = store.all()
        if not rows:
            print("目前沒有任何 Key，用 `python manage_keys.py create 名稱` 建立。")
            return
        print(f"{'key_id':<12}{'狀態':<6}{'今日用量':<12}名稱")
        for r in rows:
            # key_id 是雜湊值的前 10 碼，用它去比對今日用量
            used = sum(v for (h, _d), v in tracker._daily.items() if h.startswith(r["key_id"]))
            status = "啟用" if r.get("active", True) else "停用"
            quota = r.get("daily_quota", 100)
            usage_text = f"{used}/{quota}"
            print(f"{r['key_id']:<12}{status:<6}{usage_text:<12}{r['name']}  ({r.get('hint', '')})")

    elif args.cmd in ("disable", "enable"):
        r = store.update(args.key_id, active=(args.cmd == "enable"))
        print(f"{'已啟用' if r['active'] else '已停用'}：{r['name']}（{r['key_id']}）")

    elif args.cmd == "quota":
        r = store.update(args.key_id, daily_quota=args.quota)
        print(f"已將 {r['name']}（{r['key_id']}）的每日額度改為 {args.quota} 張")


if __name__ == "__main__":
    try:
        main()
    except KeyError as e:
        print(f"錯誤：{e.args[0]}")
        sys.exit(1)
