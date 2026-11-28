"""
API Key 管理與用量計算

- API Key 只存 SHA-256 雜湊值，不存明碼：就算 api_keys.json 外流，別人也拿不到可用的 Key。
  明碼只在建立的當下顯示一次（manage_keys.py create）。
- api_keys.json 改了（新增、停用 Key）服務會自動重新讀取，不用重啟。
- 用量記在 usage.jsonl（一行一筆），服務重啟時會從這個檔案把「今天已用量」讀回來，
  所以每日額度不會因為重啟就歸零。
"""

import hashlib
import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import date, datetime

KEY_PREFIX = "sk_style_"


def hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def key_id_of(key_hash: str) -> str:
    """給人看的短代號（雜湊前 10 碼），用來停用／查詢 Key，不會洩漏 Key 本身。"""
    return key_hash[:10]


class KeyStore:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._mtime = None
        self._data = {}

    def _reload_if_changed(self):
        try:
            mtime = os.path.getmtime(self.path)
        except FileNotFoundError:
            self._data, self._mtime = {}, None
            return
        if mtime != self._mtime:
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    self._data = json.load(f)
                self._mtime = mtime
            except (json.JSONDecodeError, OSError) as e:
                # 檔案正在被寫入或格式壞掉：保留上一份可用的設定，不讓服務中斷
                print(f"[API] 警告：{self.path} 讀取失敗，沿用上一份設定。錯誤：{e}")

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)
        self._mtime = os.path.getmtime(self.path)

    def lookup(self, raw_key: str):
        """用明碼 Key 查詢，有效就回傳該 Key 的資料（含 key_hash），否則回傳 None。"""
        if not raw_key:
            return None
        h = hash_key(raw_key)
        with self._lock:
            self._reload_if_changed()
            rec = self._data.get(h)
        if not rec or not rec.get("active", True):
            return None
        return {**rec, "key_hash": h, "key_id": key_id_of(h)}

    # ---- 以下給 manage_keys.py 用 ----

    def create(self, name: str, daily_quota: int) -> str:
        raw = KEY_PREFIX + secrets.token_urlsafe(24)
        h = hash_key(raw)
        with self._lock:
            self._reload_if_changed()
            self._data[h] = {
                "name": name,
                "active": True,
                "daily_quota": int(daily_quota),
                "hint": raw[: len(KEY_PREFIX) + 4] + "…",
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            self._save()
        return raw

    def all(self) -> list:
        with self._lock:
            self._reload_if_changed()
            return [{**rec, "key_id": key_id_of(h)} for h, rec in self._data.items()]

    def _find(self, key_id: str):
        matches = [h for h in self._data if h.startswith(key_id)]
        if len(matches) != 1:
            raise KeyError(f"找不到唯一符合的 key_id：{key_id}")
        return matches[0]

    def update(self, key_id: str, **fields):
        with self._lock:
            self._reload_if_changed()
            h = self._find(key_id)
            self._data[h].update(fields)
            self._save()
            return {**self._data[h], "key_id": key_id_of(h)}


class UsageTracker:
    """每分鐘限流 + 每日額度 + 用量紀錄。

    額度是「受理時先預扣、失敗時退還」：這樣同一把 Key 同時送很多張也不會超過額度，
    而生圖服務自己出錯的那幾次也不會算在客戶頭上。"""

    def __init__(self, log_path: str, rate_limit_per_min: int):
        self.log_path = log_path
        self.rate_limit = rate_limit_per_min
        self._lock = threading.Lock()
        self._windows = defaultdict(deque)        # key_hash -> 最近一分鐘的請求時間
        self._daily = defaultdict(int)            # (key_hash, 日期) -> 今日已用
        self._load_today()

    def _load_today(self):
        today = date.today().isoformat()
        if not os.path.exists(self.log_path):
            return
        with open(self.log_path, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("date") == today and row.get("status") == "succeeded":
                    self._daily[(row["key_hash"], today)] += 1

    def reserve(self, key_hash: str, daily_quota: int):
        """檢查限流與額度，通過就預扣一次。回傳 None 表示通過，否則回傳 (錯誤代碼, 訊息)。"""
        now = time.time()
        today = date.today().isoformat()
        with self._lock:
            win = self._windows[key_hash]
            while win and now - win[0] > 60:
                win.popleft()
            if len(win) >= self.rate_limit:
                return ("rate_limited", f"請求太頻繁，每分鐘最多 {self.rate_limit} 次，請稍後再試")
            if self._daily[(key_hash, today)] >= daily_quota:
                return ("quota_exceeded", f"今日額度已用完（每日 {daily_quota} 張），明天會重置")
            win.append(now)
            self._daily[(key_hash, today)] += 1
            return None

    def refund(self, key_hash: str):
        today = date.today().isoformat()
        with self._lock:
            if self._daily[(key_hash, today)] > 0:
                self._daily[(key_hash, today)] -= 1

    def used_today(self, key_hash: str) -> int:
        with self._lock:
            return self._daily[(key_hash, date.today().isoformat())]

    def log(self, key: dict, style: str, status: str, ms: int, job_id: str = ""):
        row = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "date": date.today().isoformat(),
            "key_hash": key["key_hash"],
            "key_id": key["key_id"],
            "name": key.get("name", ""),
            "style": style,
            "status": status,
            "ms": ms,
            "job_id": job_id,
        }
        with self._lock, open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
