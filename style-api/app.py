"""
圖片風格轉換 API 服務

風格清單、提示詞都跟 ComfyUI 的「風格轉換（選擇風格）」節點共用 style_pipeline.py。

生圖後端可以二選一（.env 的 GEN_BACKEND）：
  aihub    使用者 → 這個服務 → AIHub 雲端 API（用你的 AIHub Key）
  comfyui  使用者 → 這個服務 → DGX 上的 ComfyUI（本地模型，例如 Qwen-Image-Edit）

  - 串接方只拿得到你發給他的 Key，看不到你的 AIHub Key，也碰不到 ComfyUI
  - 每把 Key 有每分鐘限流跟每日額度，可以隨時停用

啟動：uvicorn app:app --host 0.0.0.0 --port 8000
文件：啟動後打開 http://localhost:8000/docs
"""

import asyncio
import io
import os
import secrets
import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from PIL import Image, ImageOps
from starlette.exceptions import HTTPException as StarletteHTTPException

import style_pipeline as sp
from keystore import KeyStore, UsageTracker

HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# 設定（從 .env 或環境變數讀取）
# ---------------------------------------------------------------------------

def _load_dotenv(path=os.path.join(HERE, ".env")):
    """讀取 .env（KEY=VALUE 格式），已經在環境變數裡的值優先，不會被覆蓋。"""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

# 生圖後端：aihub（呼叫 AIHub 雲端 API）或 comfyui（DGX 上的本地 ComfyUI）
GEN_BACKEND = os.environ.get("GEN_BACKEND", "aihub").strip().lower()
AIHUB_API_KEY = os.environ.get("AIHUB_API_KEY", "").strip()
COMFYUI_URLS = os.environ.get("COMFYUI_URLS", "http://127.0.0.1:8188")
COMFYUI_WORKFLOW = os.environ.get("COMFYUI_WORKFLOW", os.path.join(HERE, "workflows", "flux_schnell_img2img.json"))
COMFYUI_TIMEOUT = float(os.environ.get("COMFYUI_TIMEOUT", "300"))
COMFYUI_MEGAPIXELS = float(os.environ.get("COMFYUI_MEGAPIXELS", "1.0"))
# 圖生圖模式：保留原圖程度 → denoise（只有填了的才覆寫預設值）
DENOISE_OVERRIDES = {
    lv: float(os.environ[f"DENOISE_{lv.upper()}"])
    for lv in ("high", "medium", "low")
    if os.environ.get(f"DENOISE_{lv.upper()}", "").strip()
}
API_KEYS_FILE = os.environ.get("API_KEYS_FILE", os.path.join(HERE, "api_keys.json"))
USAGE_LOG_FILE = os.environ.get("USAGE_LOG_FILE", os.path.join(HERE, "usage.jsonl"))
RESULTS_DIR = os.environ.get("RESULTS_DIR", os.path.join(HERE, "results"))
MAX_UPLOAD_MB = float(os.environ.get("MAX_UPLOAD_MB", "10"))
MAX_IMAGE_SIDE = int(os.environ.get("MAX_IMAGE_SIDE", "2048"))
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "10"))
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT", "4"))
RESULT_TTL_HOURS = float(os.environ.get("RESULT_TTL_HOURS", "24"))
CORS_ORIGINS = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]

MAX_UPLOAD_BYTES = int(MAX_UPLOAD_MB * 1024 * 1024)
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_EXTRA_PROMPT = 300

os.makedirs(RESULTS_DIR, exist_ok=True)

# 防止「解壓縮炸彈」：檔案很小但解開後是超巨大像素的圖片，會把記憶體吃光
Image.MAX_IMAGE_PIXELS = 40_000_000
warnings.simplefilter("error", Image.DecompressionBombWarning)

keystore = KeyStore(API_KEYS_FILE)
usage = UsageTracker(USAGE_LOG_FILE, RATE_LIMIT_PER_MIN)
executor = ThreadPoolExecutor(max_workers=MAX_CONCURRENT)  # 同時最多幾張圖在生成（超過的排隊）

comfy = None              # ComfyUIBackend，GEN_BACKEND=comfyui 時才會建立
backend_problem = ""      # 後端設定有問題時的說明（印在終端機、/health 看得到）

if GEN_BACKEND == "comfyui":
    from comfy_backend import ComfyUIBackend, WorkflowError

    workflow_path = COMFYUI_WORKFLOW if os.path.isabs(COMFYUI_WORKFLOW) else os.path.join(HERE, COMFYUI_WORKFLOW)
    try:
        comfy = ComfyUIBackend(COMFYUI_URLS, workflow_path, timeout=COMFYUI_TIMEOUT,
                               denoise=DENOISE_OVERRIDES, megapixels=COMFYUI_MEGAPIXELS)
        mode = "圖生圖" if comfy.info["mode"] == "img2img" else "編輯"
        extra = f"，denoise 高/中/低 = {comfy.denoise['high']}/{comfy.denoise['medium']}/{comfy.denoise['low']}" \
            if comfy.info["mode"] == "img2img" else ""
        print(f"[API] 生圖後端：ComfyUI {comfy.urls}，{mode}模式，工作流 {workflow_path}{extra}")
    except WorkflowError as e:
        backend_problem = str(e)
elif GEN_BACKEND == "aihub":
    if not AIHUB_API_KEY:
        backend_problem = "沒有設定 AIHUB_API_KEY"
else:
    backend_problem = f"GEN_BACKEND 只能是 aihub 或 comfyui，目前是 {GEN_BACKEND!r}"

if backend_problem:
    print(f"[API] 警告：{backend_problem}。轉換端點會回傳 503，請修正 .env 後重啟。")


# ---------------------------------------------------------------------------
# 風格清單：給 API 用的英文 id ↔ 節點下拉選單上的中文名稱
# custom_styles.json 裡自訂的風格沒有英文 id，直接用中文名稱當 id。
# ---------------------------------------------------------------------------

STYLE_IDS = {
    "anime": "日系動漫",
    "watercolor": "水彩畫",
    "oil_painting": "油畫",
    "pencil_sketch": "鉛筆素描",
    "3d_cartoon": "3D 卡通",
    "pixel_art": "像素藝術",
    "cyberpunk": "賽博龐克",
    "chinese_ink": "中國水墨",
    "ukiyoe": "浮世繪",
    "pop_art": "普普藝術",
    "comic": "美式漫畫",
    "claymation": "黏土動畫",
    "vintage_film": "復古底片",
    "low_poly": "低多邊形",
    "stained_glass": "彩繪玻璃",
}

PRESERVE_MAP = {
    "high": sp.PRESERVE_HIGH,
    "medium": sp.PRESERVE_MEDIUM,
    "low": sp.PRESERVE_LOW,
}


def styles_catalog() -> list:
    name_to_id = {v: k for k, v in STYLE_IDS.items()}
    return [{"id": name_to_id.get(name, name), "name": name} for name in sp.list_style_names()]


def resolve_style(value: str) -> tuple:
    """接受英文 id 或中文名稱，回傳 (id, 中文名稱)。"""
    value = (value or "").strip()
    all_names = sp.get_all_styles()
    if value in STYLE_IDS and STYLE_IDS[value] in all_names:
        return value, STYLE_IDS[value]
    if value in all_names:
        name_to_id = {v: k for k, v in STYLE_IDS.items()}
        return name_to_id.get(value, value), value
    raise ApiError(400, "invalid_style", f"不支援的風格：{value!r}，請先呼叫 GET /v1/styles 取得可用清單")


# ---------------------------------------------------------------------------
# 統一的錯誤格式：{"error": {"code": "...", "message": "..."}}
# ---------------------------------------------------------------------------

class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def _err(status, code, message):
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


app = FastAPI(
    title="圖片風格轉換 API",
    version="1.0.0",
    description=(
        "上傳一張圖片並選擇風格，回傳轉換後的圖片。\n\n"
        "**驗證**：Header 帶 `Authorization: Bearer <API Key>`（或 `X-API-Key: <API Key>`）。\n\n"
        "**兩種呼叫方式**：\n"
        "- `POST /v1/stylize`：同步，等待約 10–60 秒後直接回傳圖片，最簡單\n"
        "- `POST /v1/jobs` → `GET /v1/jobs/{job_id}`：非同步，先拿 job_id 再查結果，適合前端顯示進度\n\n"
        "**錯誤格式**：`{\"error\": {\"code\": \"...\", \"message\": \"...\"}}`"
    ),
)
if CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "X-API-Key", "Content-Type"],
        expose_headers=["X-Style", "X-Quota-Remaining"],
    )


@app.exception_handler(ApiError)
async def _api_error_handler(request: Request, exc: ApiError):
    return _err(exc.status, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def _validation_handler(request: Request, exc: RequestValidationError):
    fields = ", ".join(".".join(str(p) for p in e.get("loc", [])[1:]) for e in exc.errors())
    return _err(422, "invalid_request", f"缺少必要欄位或格式錯誤：{fields}")


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request: Request, exc: StarletteHTTPException):
    return _err(exc.status_code, "http_error", str(exc.detail))


# ---------------------------------------------------------------------------
# 驗證、額度、圖片檢查
# ---------------------------------------------------------------------------

def require_key(
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None),
) -> dict:
    raw = x_api_key
    if not raw and authorization and authorization.lower().startswith("bearer "):
        raw = authorization[7:]
    if not raw:
        raise ApiError(401, "missing_api_key", "請在 Header 帶上 Authorization: Bearer <你的 API Key>")
    key = keystore.lookup(raw.strip())
    if not key:
        raise ApiError(401, "invalid_api_key", "API Key 無效或已停用")
    return key


def _check_service_ready():
    if backend_problem:
        raise ApiError(503, "service_not_configured", "服務尚未設定完成，請聯絡服務提供者")


def _reserve(key: dict):
    problem = usage.reserve(key["key_hash"], int(key.get("daily_quota", 100)))
    if problem:
        raise ApiError(429, *problem)


async def _read_image(upload: UploadFile) -> Image.Image:
    data = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "file_too_large", f"圖片太大，上限 {MAX_UPLOAD_MB:g} MB")
    if not data:
        raise ApiError(400, "invalid_image", "沒有收到圖片內容")
    try:
        probe = Image.open(io.BytesIO(data))
        fmt = probe.format
        probe.verify()
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")  # 手機照片的旋轉方向轉正
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise ApiError(400, "invalid_image", "圖片像素數過大")
    except Exception:
        raise ApiError(400, "invalid_image", "無法讀取這個檔案，請上傳 JPG、PNG 或 WebP 圖片")
    if fmt not in ALLOWED_FORMATS:
        raise ApiError(400, "invalid_image", f"不支援的圖片格式 {fmt}，請上傳 JPG、PNG 或 WebP")
    if max(img.size) > MAX_IMAGE_SIDE:
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.LANCZOS)
    return img


def _validate_options(style: str, preserve: str, extra_prompt: str) -> tuple:
    style_id, style_name = resolve_style(style)
    if preserve not in PRESERVE_MAP:
        raise ApiError(400, "invalid_preserve", "preserve 只能是 high、medium、low 其中之一")
    extra_prompt = (extra_prompt or "").strip()
    if len(extra_prompt) > MAX_EXTRA_PROMPT:
        raise ApiError(400, "extra_prompt_too_long", f"extra_prompt 最多 {MAX_EXTRA_PROMPT} 字")
    return style_id, style_name, PRESERVE_MAP[preserve], extra_prompt


def _run_stylize(img, style_name, preserve_level, extra_prompt, match_input_size) -> Image.Image:
    out = sp.stylize_image(
        img, style_name, AIHUB_API_KEY,
        preserve_level=preserve_level, extra_prompt=extra_prompt,
        match_input_size=match_input_size,
        generator=comfy.generate if comfy else None,
    )
    return out["image"]


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")  # 不寫入任何 metadata，不會像 ComfyUI 存圖那樣把 Key 存進去
    return buf.getvalue()


UPSTREAM_FAIL_MSG = "生圖服務暫時無法使用，請稍後再試（這次不會扣額度）"


# ---------------------------------------------------------------------------
# 公開端點
# ---------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
def demo_page():
    return FileResponse(os.path.join(HERE, "static", "index.html"))


@app.get("/health", tags=["系統"])
def health():
    out = {"status": "not_configured" if backend_problem else "ok", "backend": GEN_BACKEND,
           "configured": not backend_problem}
    if comfy:
        out["comfyui"] = [{k: v for k, v in row.items() if k != "url"} for row in comfy.health()]
        if not any(r["reachable"] for r in out["comfyui"]):
            out["status"] = "degraded"
    return out


@app.get("/v1/styles", tags=["風格"], summary="列出所有可用風格")
def list_styles():
    """回傳所有可選的風格。呼叫轉換時 `style` 欄位填 `id`（也接受中文 `name`）。"""
    return {
        "styles": styles_catalog(),
        "preserve_levels": [
            {"id": "high", "name": "高：盡量維持原圖構圖，只換畫風"},
            {"id": "medium", "name": "中：保留主體，風格明顯（預設）"},
            {"id": "low", "name": "低：只把原圖當靈感，大膽重繪"},
        ],
    }


@app.get("/v1/usage", tags=["帳號"], summary="查詢這把 Key 今天的用量")
def get_usage(key: dict = Depends(require_key)):
    used = usage.used_today(key["key_hash"])
    quota = int(key.get("daily_quota", 100))
    return {"name": key.get("name", ""), "used_today": used, "daily_quota": quota,
            "remaining": max(0, quota - used), "rate_limit_per_min": RATE_LIMIT_PER_MIN}


# ---------------------------------------------------------------------------
# 同步轉換：等結果出來直接回傳圖片
# ---------------------------------------------------------------------------

@app.post(
    "/v1/stylize", tags=["轉換"], summary="同步轉換（直接回傳圖片）",
    responses={200: {"content": {"image/png": {}}, "description": "轉換後的 PNG 圖片"}},
)
async def stylize_sync(
    image: UploadFile = File(..., description="要轉換的圖片（JPG / PNG / WebP）"),
    style: str = Form(..., description="風格 id，例如 anime、watercolor；完整清單見 GET /v1/styles"),
    preserve: str = Form("medium", description="保留原圖程度：high / medium / low"),
    extra_prompt: str = Form("", description="額外要求（選填，最多 300 字），例如「背景改成夜晚」"),
    match_input_size: bool = Form(True, description="輸出尺寸是否跟原圖一樣"),
    key: dict = Depends(require_key),
):
    """等待轉換完成（通常 10–60 秒）後直接回傳 PNG。請把 HTTP 逾時設長一點（建議 180 秒）。"""
    _check_service_ready()
    style_id, style_name, preserve_level, extra_prompt = _validate_options(style, preserve, extra_prompt)
    img = await _read_image(image)
    _reserve(key)

    t0 = time.time()
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            executor, _run_stylize, img, style_name, preserve_level, extra_prompt, match_input_size
        )
    except Exception as e:
        usage.refund(key["key_hash"])
        usage.log(key, style_id, "failed", int((time.time() - t0) * 1000))
        print(f"[API] 轉換失敗（{key['name']} / {style_id}）：{e}")
        raise ApiError(502, "upstream_error", UPSTREAM_FAIL_MSG)

    usage.log(key, style_id, "succeeded", int((time.time() - t0) * 1000))
    remaining = max(0, int(key.get("daily_quota", 100)) - usage.used_today(key["key_hash"]))
    return Response(
        content=_png_bytes(result), media_type="image/png",
        headers={"X-Style": style_id, "X-Quota-Remaining": str(remaining)},
    )


# ---------------------------------------------------------------------------
# 非同步任務：先拿 job_id，再查狀態、取圖
# 任務狀態存在記憶體裡，服務重啟後舊的 job 會查不到（圖片檔仍在 results/ 直到過期清除）。
# ---------------------------------------------------------------------------

jobs = {}
jobs_lock = threading.Lock()


def _job_public(job: dict) -> dict:
    out = {k: job[k] for k in ("job_id", "status", "style", "preserve", "created_at", "finished_at")}
    if job["status"] == "succeeded":
        out["result_url"] = f"/v1/jobs/{job['job_id']}/image"
    if job["status"] == "failed":
        out["error"] = {"code": "upstream_error", "message": UPSTREAM_FAIL_MSG}
    return out


def _job_worker(job_id, key, img, style_id, style_name, preserve_level, extra_prompt, match_input_size):
    with jobs_lock:
        jobs[job_id]["status"] = "processing"
    t0 = time.time()
    try:
        result = _run_stylize(img, style_name, preserve_level, extra_prompt, match_input_size)
        path = os.path.join(RESULTS_DIR, f"{job_id}.png")
        with open(path, "wb") as f:
            f.write(_png_bytes(result))
        status = "succeeded"
    except Exception as e:
        print(f"[API] 任務 {job_id} 失敗（{key['name']} / {style_id}）：{e}")
        usage.refund(key["key_hash"])
        path, status = None, "failed"
    usage.log(key, style_id, status, int((time.time() - t0) * 1000), job_id=job_id)
    with jobs_lock:
        jobs[job_id].update(
            status=status, result_path=path,
            finished_at=datetime.now().isoformat(timespec="seconds"),
        )


@app.post("/v1/jobs", tags=["轉換"], summary="建立非同步轉換任務", status_code=202)
async def create_job(
    image: UploadFile = File(..., description="要轉換的圖片（JPG / PNG / WebP）"),
    style: str = Form(..., description="風格 id，例如 anime、watercolor；完整清單見 GET /v1/styles"),
    preserve: str = Form("medium", description="保留原圖程度：high / medium / low"),
    extra_prompt: str = Form("", description="額外要求（選填，最多 300 字）"),
    match_input_size: bool = Form(True, description="輸出尺寸是否跟原圖一樣"),
    key: dict = Depends(require_key),
):
    """立刻回傳 `job_id`，之後用 `GET /v1/jobs/{job_id}` 每 2–3 秒查一次，
    `status` 變成 `succeeded` 後用 `result_url` 下載圖片。"""
    _check_service_ready()
    style_id, style_name, preserve_level, extra_prompt = _validate_options(style, preserve, extra_prompt)
    img = await _read_image(image)
    _reserve(key)

    job_id = "job_" + secrets.token_urlsafe(12)
    job = {
        "job_id": job_id, "status": "queued", "style": style_id, "preserve": preserve,
        "created_at": datetime.now().isoformat(timespec="seconds"), "finished_at": None,
        "key_hash": key["key_hash"], "result_path": None, "created_ts": time.time(),
    }
    with jobs_lock:
        jobs[job_id] = job
    executor.submit(_job_worker, job_id, key, img, style_id, style_name, preserve_level,
                    extra_prompt, match_input_size)
    return _job_public(job)


def _get_own_job(job_id: str, key: dict) -> dict:
    with jobs_lock:
        job = jobs.get(job_id)
    # 不是自己的 job 一律當作不存在，避免別人猜 job_id 拿到你的圖
    if not job or job["key_hash"] != key["key_hash"]:
        raise ApiError(404, "job_not_found", "找不到這個任務（可能已過期或不屬於這把 API Key）")
    return job


@app.get("/v1/jobs/{job_id}", tags=["轉換"], summary="查詢任務狀態")
def get_job(job_id: str, key: dict = Depends(require_key)):
    """status：queued（排隊中）→ processing（轉換中）→ succeeded（完成）／failed（失敗）"""
    return _job_public(_get_own_job(job_id, key))


@app.get(
    "/v1/jobs/{job_id}/image", tags=["轉換"], summary="下載任務結果圖片",
    responses={200: {"content": {"image/png": {}}}},
)
def get_job_image(job_id: str, key: dict = Depends(require_key)):
    job = _get_own_job(job_id, key)
    if job["status"] != "succeeded" or not job["result_path"] or not os.path.exists(job["result_path"]):
        raise ApiError(409, "result_not_ready", f"結果還沒好（目前狀態：{job['status']}）")
    return FileResponse(job["result_path"], media_type="image/png", filename=f"{job_id}.png")


# ---------------------------------------------------------------------------
# 背景清理：刪除過期的任務跟結果圖
# ---------------------------------------------------------------------------

def _cleanup_loop():
    while True:
        time.sleep(600)
        cutoff = time.time() - RESULT_TTL_HOURS * 3600
        with jobs_lock:
            expired = [jid for jid, j in jobs.items() if j["created_ts"] < cutoff]
            for jid in expired:
                jobs.pop(jid, None)
        for name in os.listdir(RESULTS_DIR):
            path = os.path.join(RESULTS_DIR, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.remove(path)
            except OSError:
                pass


threading.Thread(target=_cleanup_loop, daemon=True).start()
