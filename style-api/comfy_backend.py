"""
ComfyUI 生圖後端：把風格轉換送到 DGX 上的 ComfyUI（本地模型）跑，不用 AIHub。

做法：你在 ComfyUI 裡把工作流做好、匯出成「API 格式」的 JSON，
這個模組每次收到請求就：
  1. 把使用者的圖縮放到約 1MP（邊長為 16 的倍數）後上傳到 ComfyUI（POST /upload/image）
  2. 把工作流裡的提示詞佔位符換成風格提示詞、Load Image 換成剛上傳的圖、
     亂數種子換成新的隨機值；圖生圖模式還會依「保留原圖程度」設定 denoise
  3. 送出（POST /prompt），輪詢結果（GET /history），下載輸出圖（GET /view）

支援兩種工作流，看正向提示詞欄位填的是哪個佔位符：

  {{STYLE_DESC}}   圖生圖模式：給一般文字生圖模型（FLUX schnell/dev、SDXL…）
                   提示詞只放風格描述；保留原圖程度 → KSampler 的 denoise（高=少重畫）
  {{STYLE_PROMPT}} 編輯模式：給圖片編輯模型（Qwen-Image-Edit、FLUX Kontext…）
                   提示詞是完整的「把這張圖改成某風格、構圖不變」指令

其他條件：
  - 只有一個 Load Image 節點；有多個的話把要放使用者圖片的那個標題改成 INPUT_IMAGE
  - 只有一個 Save Image / Preview Image 節點；有多個的話把要的那個標題改成 OUTPUT

多張 GPU：每張 GPU 開一個 ComfyUI（不同 port），COMFYUI_URLS 用逗號列出全部，
這裡會把請求分給目前手上工作最少的那一個。

自我檢查（在 DGX 上執行）：
  python comfy_backend.py workflows/style_edit.json                    只檢查工作流格式
  python comfy_backend.py workflows/style_edit.json --test photo.jpg   實際跑一張測試圖
"""

import copy
import io
import json
import random
import threading
import time
import uuid

import requests
from PIL import Image

PLACEHOLDER = "{{STYLE_PROMPT}}"     # 編輯模式：完整編輯指令
DESC_PLACEHOLDER = "{{STYLE_DESC}}"  # 圖生圖模式：只有風格描述
IMAGE_LOADERS = {"LoadImage"}

# 圖生圖模式：保留原圖程度 → denoise。數字越大＝重畫越多、風格越強、越不像原圖。
# 這是給 FLUX schnell 的起始值，實際效果請用自己的圖測過再用 .env 調整。
DEFAULT_DENOISE = {"high": 0.55, "medium": 0.7, "low": 0.85}
IMAGE_OUTPUTS = {"SaveImage", "PreviewImage"}
SEED_KEYS = ("seed", "noise_seed")
UPLOAD_SUBFOLDER = "style_api"   # 上傳的圖會放在 ComfyUI/input/style_api/，要清理直接刪這個資料夾


class WorkflowError(Exception):
    pass


class _Unreachable(RuntimeError):
    """連不上某一台 ComfyUI（網路層錯誤），可以換下一台重試。"""


def _title(node: dict) -> str:
    return (node.get("_meta") or {}).get("title", "").strip()


def analyze_workflow(wf: dict) -> dict:
    """檢查工作流 JSON，找出要替換的節點。格式不對就丟出看得懂的錯誤訊息。"""
    if isinstance(wf, dict) and "nodes" in wf and "links" in wf:
        raise WorkflowError(
            "這是 ComfyUI 一般存檔格式，不是 API 格式。請在 ComfyUI 選單用「匯出 (API)」/"
            "「Export (API)」重新匯出（舊版要先在設定開 Dev mode，再用 Save (API Format)）。"
        )
    nodes = {nid: n for nid, n in (wf or {}).items() if isinstance(n, dict) and "class_type" in n}
    if not nodes:
        raise WorkflowError("工作流裡沒有任何節點，請確認是 ComfyUI 匯出的 API 格式 JSON")

    # 1. 使用者圖片要放進哪個 Load Image
    loaders = [nid for nid, n in nodes.items() if n["class_type"] in IMAGE_LOADERS]
    titled = [nid for nid in loaders if _title(nodes[nid]).upper() == "INPUT_IMAGE"]
    if titled:
        image_node = titled[0]
    elif len(loaders) == 1:
        image_node = loaders[0]
    elif not loaders:
        raise WorkflowError("工作流裡找不到 Load Image（載入圖片）節點")
    else:
        raise WorkflowError(
            f"工作流裡有 {len(loaders)} 個 Load Image 節點，請把要放使用者圖片的那個節點標題改成 INPUT_IMAGE，"
            "其他用不到的請刪掉"
        )

    # 2. 提示詞要填在哪裡，順便決定模式
    prompt_slots = [
        (nid, key)
        for nid, n in nodes.items()
        for key, val in (n.get("inputs") or {}).items()
        if isinstance(val, str) and (PLACEHOLDER in val or DESC_PLACEHOLDER in val)
    ]
    if not prompt_slots:
        raise WorkflowError(
            f"工作流裡找不到提示詞佔位符。請在正向提示詞欄位填入 {DESC_PLACEHOLDER}（一般生圖模型做圖生圖，"
            f"例如 FLUX schnell）或 {PLACEHOLDER}（圖片編輯模型，例如 Qwen-Image-Edit）後再匯出"
        )
    uses_desc = any(DESC_PLACEHOLDER in nodes[nid]["inputs"][k] for nid, k in prompt_slots)
    uses_full = any(PLACEHOLDER in nodes[nid]["inputs"][k] for nid, k in prompt_slots)
    if uses_desc and uses_full:
        raise WorkflowError(f"{DESC_PLACEHOLDER} 跟 {PLACEHOLDER} 只能擇一使用")
    mode = "img2img" if uses_desc else "edit"

    # 圖生圖模式：要能調 denoise，不然「保留原圖程度」沒有作用
    denoise_slots = [
        (nid, "denoise")
        for nid, n in nodes.items()
        if isinstance((n.get("inputs") or {}).get("denoise"), (int, float))
    ]
    if mode == "img2img" and not denoise_slots:
        raise WorkflowError(
            "圖生圖模式需要有 denoise 參數的取樣節點（例如 KSampler），找不到的話「保留原圖程度」會沒有作用"
        )

    # 3. 結果從哪個節點拿
    outputs = [nid for nid, n in nodes.items() if n["class_type"] in IMAGE_OUTPUTS]
    titled = [nid for nid in outputs if _title(nodes[nid]).upper() == "OUTPUT"]
    if titled:
        output_node = titled[0]
    elif len(outputs) == 1:
        output_node = outputs[0]
    elif not outputs:
        raise WorkflowError("工作流裡找不到 Save Image（儲存圖片）或 Preview Image（預覽圖片）節點")
    else:
        raise WorkflowError(f"工作流裡有 {len(outputs)} 個輸出圖片節點，請把要的那個節點標題改成 OUTPUT")

    # 4. 亂數種子（每次都換，不然同一張圖同一個風格永遠生一樣的結果）
    seed_slots = [
        (nid, key)
        for nid, n in nodes.items()
        for key in SEED_KEYS
        if isinstance((n.get("inputs") or {}).get(key), int)
    ]

    return {
        "mode": mode,
        "image_node": image_node,
        "prompt_slots": prompt_slots,
        "denoise_slots": denoise_slots if mode == "img2img" else [],
        "output_node": output_node,
        "seed_slots": seed_slots,
        "node_count": len(nodes),
        "extra_loaders": [nid for nid in loaders if nid != image_node],
    }


def _extract_error(history_entry: dict) -> str:
    """從 ComfyUI 的 history 裡挖出執行錯誤的說明。"""
    for msg in (history_entry.get("status") or {}).get("messages", []):
        if isinstance(msg, list) and len(msg) == 2 and msg[0] == "execution_error":
            d = msg[1] or {}
            return f"節點 {d.get('node_id')}（{d.get('node_type')}）執行失敗：{d.get('exception_message', '').strip()}"
    return "ComfyUI 執行失敗（沒有詳細訊息，請看 ComfyUI 終端機）"


def _prepare_image(image: Image.Image, megapixels: float) -> Image.Image:
    """縮放到大約 megapixels 百萬像素、長寬都是 16 的倍數，維持原圖比例。
    圖生圖時輸出尺寸＝輸入尺寸：太大會很慢甚至爆記憶體，太小模型畫不出細節；
    FLUX 系列要求長寬是 16 的倍數，不然會被裁切或報錯。"""
    if not megapixels or megapixels <= 0:
        return image
    w, h = image.size
    scale = (megapixels * 1_000_000 / (w * h)) ** 0.5
    nw = max(16, int(round(w * scale / 16)) * 16)
    nh = max(16, int(round(h * scale / 16)) * 16)
    if (nw, nh) == (w, h):
        return image
    return image.resize((nw, nh), Image.LANCZOS)


class ComfyUIBackend:
    def __init__(self, urls, workflow_path: str, timeout: float = 300, poll_interval: float = 1.0,
                 denoise: dict = None, megapixels: float = 1.0):
        if isinstance(urls, str):
            urls = [u for u in urls.split(",")]
        self.urls = [u.strip().rstrip("/") for u in urls if u.strip()]
        if not self.urls:
            raise WorkflowError("沒有設定 COMFYUI_URLS")
        self.workflow_path = workflow_path
        try:
            with open(workflow_path, "r", encoding="utf-8") as f:
                self.workflow = json.load(f)
        except FileNotFoundError:
            raise WorkflowError(f"找不到工作流檔案：{workflow_path}")
        except json.JSONDecodeError as e:
            raise WorkflowError(f"工作流檔案不是合法的 JSON：{e}")
        self.info = analyze_workflow(self.workflow)
        self.denoise = {**DEFAULT_DENOISE, **(denoise or {})}
        for k, v in self.denoise.items():
            if not 0 < float(v) <= 1:
                raise WorkflowError(f"denoise 必須介於 0 到 1 之間，{k} 目前是 {v}")
        self.megapixels = megapixels
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.client_id = "style_api_" + uuid.uuid4().hex[:8]
        self._lock = threading.Lock()
        self._inflight = {u: 0 for u in self.urls}
        self._down_until = {}
        # 連本機 ComfyUI 不要走系統代理
        self._session = requests.Session()
        self._session.trust_env = False

    # ---- 對外 ----

    def generate(self, image: Image.Image, prompt: str, style_description: str = "",
                 preserve_level: str = "", extra_prompt: str = "") -> Image.Image:
        """給 style_pipeline 用的生圖函式：(圖片, 提示詞, 風格資訊) -> 結果圖片。
        編輯模式直接用 prompt；圖生圖模式改用風格描述組成的提示詞，並依保留程度設定 denoise。
        連不上某一台 ComfyUI 時，會暫時跳過它（30 秒），改送下一台。"""
        import style_pipeline as sp

        if self.info["mode"] == "img2img":
            if not style_description:
                raise ValueError("圖生圖模式需要 style_description")
            prompt = sp.build_img2img_prompt(style_description, extra_prompt)
            level = {sp.PRESERVE_HIGH: "high", sp.PRESERVE_MEDIUM: "medium", sp.PRESERVE_LOW: "low"}.get(
                preserve_level, "medium")
            denoise = float(self.denoise[level])
        else:
            denoise = None

        image = _prepare_image(image.convert("RGB"), self.megapixels)
        tried = set()
        last_error = None
        while len(tried) < len(self.urls):
            base = self._acquire(exclude=tried)
            tried.add(base)
            try:
                uploaded = self._upload(base, image)
            except _Unreachable as e:
                self._mark_down(base)
                last_error = e
                self._release(base)
                continue
            try:
                wf = self._build(uploaded, prompt, denoise)
                prompt_id = self._submit(base, wf)
                return self._wait(base, prompt_id)
            finally:
                self._release(base)
        raise RuntimeError(f"所有 ComfyUI 都連不上：{last_error}")

    def health(self) -> list:
        out = []
        for base in self.urls:
            row = {"url": base, "reachable": False, "inflight": self._inflight.get(base, 0)}
            try:
                r = self._session.get(f"{base}/queue", timeout=3)
                q = r.json()
                row.update(reachable=True, running=len(q.get("queue_running", [])),
                           pending=len(q.get("queue_pending", [])))
            except Exception as e:
                row["error"] = str(e)[:200]
            out.append(row)
        return out

    # ---- 內部 ----

    def _acquire(self, exclude=()) -> str:
        """挑手上工作最少、而且沒被標記成離線的那台。全部都離線時還是會挑一台試試看。"""
        now = time.time()
        with self._lock:
            candidates = [u for u in self.urls if u not in exclude] or list(self.urls)
            alive = [u for u in candidates if self._down_until.get(u, 0) < now] or candidates
            base = min(alive, key=lambda u: self._inflight[u])
            self._inflight[base] += 1
            return base

    def _mark_down(self, base: str, seconds: float = 30):
        with self._lock:
            self._down_until[base] = time.time() + seconds
        print(f"[API] ComfyUI {base} 連不上，{seconds:.0f} 秒內先跳過")

    def _release(self, base: str):
        with self._lock:
            self._inflight[base] -= 1

    def _upload(self, base: str, image: Image.Image) -> str:
        buf = io.BytesIO()
        image.convert("RGB").save(buf, format="PNG")
        name = f"{uuid.uuid4().hex}.png"
        try:
            r = self._session.post(
                f"{base}/upload/image",
                files={"image": (name, buf.getvalue(), "image/png")},
                data={"type": "input", "subfolder": UPLOAD_SUBFOLDER, "overwrite": "true"},
                timeout=30,
            )
        except requests.RequestException as e:
            raise _Unreachable(f"連不上 ComfyUI（{base}）：{e}")
        if r.status_code != 200:
            raise RuntimeError(f"上傳圖片到 ComfyUI 失敗（{r.status_code}）：{r.text[:300]}")
        d = r.json()
        return f"{d['subfolder']}/{d['name']}" if d.get("subfolder") else d["name"]

    def _build(self, uploaded_name: str, prompt: str, denoise=None) -> dict:
        wf = copy.deepcopy(self.workflow)
        wf[self.info["image_node"]]["inputs"]["image"] = uploaded_name
        for nid, key in self.info["prompt_slots"]:
            text = wf[nid]["inputs"][key]
            wf[nid]["inputs"][key] = text.replace(PLACEHOLDER, prompt).replace(DESC_PLACEHOLDER, prompt)
        for nid, key in self.info["seed_slots"]:
            wf[nid]["inputs"][key] = random.randint(0, 2**48)
        if denoise is not None:
            for nid, key in self.info["denoise_slots"]:
                wf[nid]["inputs"][key] = denoise
        return wf

    def _submit(self, base: str, wf: dict) -> str:
        try:
            r = self._session.post(f"{base}/prompt", json={"prompt": wf, "client_id": self.client_id}, timeout=30)
        except requests.RequestException as e:
            raise RuntimeError(f"連不上 ComfyUI（{base}）：{e}")
        if r.status_code != 200:
            # 工作流驗證失敗（缺模型檔、節點不存在…）會在這裡回 400，訊息很有用，完整帶出來
            try:
                d = r.json()
                msg = (d.get("error") or {}).get("message", "")
                details = []
                for nid, ne in (d.get("node_errors") or {}).items():
                    for e in ne.get("errors", []):
                        details.append(f"節點 {nid}（{ne.get('class_type')}）：{e.get('message')} {e.get('details', '')}")
                raise RuntimeError(f"ComfyUI 拒絕這個工作流：{msg}\n" + "\n".join(details))
            except ValueError:
                raise RuntimeError(f"ComfyUI 拒絕這個工作流（{r.status_code}）：{r.text[:300]}")
        return r.json()["prompt_id"]

    def _wait(self, base: str, prompt_id: str) -> Image.Image:
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            time.sleep(self.poll_interval)
            try:
                r = self._session.get(f"{base}/history/{prompt_id}", timeout=10)
                entry = r.json().get(prompt_id)
            except (requests.RequestException, ValueError):
                continue  # ComfyUI 忙的時候偶爾會慢，下一輪再查
            if not entry:
                continue
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                raise RuntimeError(_extract_error(entry))
            if not status.get("completed", True):
                continue
            images = (entry.get("outputs", {}).get(self.info["output_node"]) or {}).get("images") or []
            if not images:
                raise RuntimeError(f"工作流執行完了，但輸出節點 {self.info['output_node']} 沒有產生圖片")
            img = images[0]
            v = self._session.get(
                f"{base}/view",
                params={"filename": img["filename"], "subfolder": img.get("subfolder", ""), "type": img.get("type", "output")},
                timeout=30,
            )
            if v.status_code != 200:
                raise RuntimeError(f"下載 ComfyUI 結果圖失敗（{v.status_code}）")
            return Image.open(io.BytesIO(v.content)).convert("RGB")

        # 逾時：把還在排隊的任務撤掉，避免 GPU 白跑
        try:
            self._session.post(f"{base}/queue", json={"delete": [prompt_id]}, timeout=5)
        except requests.RequestException:
            pass
        raise RuntimeError(f"ComfyUI 超過 {self.timeout:.0f} 秒沒有完成")


# ---------------------------------------------------------------------------
# 命令列自我檢查
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    import os

    p = argparse.ArgumentParser(description="檢查工作流 JSON，或實際跑測試圖")
    p.add_argument("workflow")
    p.add_argument("--url", default=os.environ.get("COMFYUI_URLS", "http://127.0.0.1:8188"))
    p.add_argument("--test", metavar="IMAGE", help="實際送一張圖到 ComfyUI 測試")
    p.add_argument("--style", default="水彩畫", help="測試用的風格名稱，預設 水彩畫")
    p.add_argument("--all-levels", action="store_true",
                   help="高／中／低三種保留程度各生一張、排成比較圖，用來調整 denoise")
    for lv in ("high", "medium", "low"):
        p.add_argument(f"--denoise-{lv}", type=float, default=None, help=f"覆寫 {lv} 的 denoise")
    args = p.parse_args()

    overrides = {lv: getattr(args, f"denoise_{lv}") for lv in ("high", "medium", "low")
                 if getattr(args, f"denoise_{lv}") is not None}
    try:
        backend = ComfyUIBackend(args.url, args.workflow, denoise=overrides)
    except WorkflowError as e:
        print(f"❌ {e}")
        raise SystemExit(1)

    info = backend.info
    mode_text = "圖生圖（一般生圖模型，用 denoise 控制保留程度）" if info["mode"] == "img2img" else "編輯（圖片編輯模型）"
    print(f"✅ 工作流格式正確（{info['node_count']} 個節點）")
    print(f"   模式       → {mode_text}")
    print(f"   使用者圖片 → 節點 {info['image_node']}")
    print(f"   提示詞     → " + "、".join(f"節點 {n} 的 {k}" for n, k in info["prompt_slots"]))
    if info["mode"] == "img2img":
        d = backend.denoise
        print(f"   denoise    → " + "、".join(f"節點 {n}" for n, _ in info["denoise_slots"])
              + f"（高 {d['high']}／中 {d['medium']}／低 {d['low']}）")
    print(f"   取結果     → 節點 {info['output_node']}")
    print(f"   隨機種子   → " + ("、".join(f"節點 {n} 的 {k}" for n, k in info["seed_slots"]) or "（沒有，結果每次會一樣）"))
    if info["extra_loaders"]:
        print(f"   ⚠️ 還有其他 Load Image 節點 {info['extra_loaders']}，它們指定的圖片必須存在於 ComfyUI 的 input 資料夾")

    for row in backend.health():
        mark = "✅" if row["reachable"] else "❌"
        extra = f"執行中 {row.get('running')}、排隊 {row.get('pending')}" if row["reachable"] else row.get("error", "")
        print(f"{mark} ComfyUI {row['url']}：{extra}")

    if args.test:
        import style_pipeline as sp
        from PIL import ImageDraw

        src = Image.open(args.test)
        levels = [sp.PRESERVE_HIGH, sp.PRESERVE_MEDIUM, sp.PRESERVE_LOW] if args.all_levels else [sp.PRESERVE_MEDIUM]
        results = []
        for lv in levels:
            print(f"\n送出測試圖（風格：{args.style}／保留程度：{lv}）…")
            t0 = time.time()
            out = sp.stylize_image(src, args.style, "", preserve_level=lv, generator=backend.generate)
            print(f"✅ 完成，花了 {time.time() - t0:.1f} 秒")
            results.append(out["image"])

        if len(results) == 1:
            results[0].save("test_output.png")
            print("結果存在 test_output.png")
        else:
            # 原圖 + 三種程度排成一排，方便比較該怎麼調 denoise
            cells = [src.convert("RGB").resize(results[0].size)] + results
            labels = ["original"] + [f"{k} denoise={backend.denoise[k]}" for k in ("high", "medium", "low")]
            w, h = results[0].size
            sheet = Image.new("RGB", (w * len(cells), h + 40), (255, 255, 255))
            draw = ImageDraw.Draw(sheet)
            for i, (im, lb) in enumerate(zip(cells, labels)):
                sheet.paste(im, (i * w, 40))
                draw.text((i * w + 10, 12), lb, fill=(0, 0, 0))
            sheet.save("test_levels.png")
            print("\n比較圖存在 test_levels.png（原圖／高／中／低）")
