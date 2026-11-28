"""
風格轉換核心流程模組（獨立於 ComfyUI）

跟 VPP 套件的 vpp_pipeline.py 一樣的設計：所有業務邏輯都放在這裡，
nodes.py 只負責格式轉換跟包成 ComfyUI 節點。這樣同一套邏輯之後也可以
直接拿去包成 FastAPI / Gradio，不用維護兩份。

使用的是 AIHub 的圖生圖端點（/v1/images/edits），跟 VPP 共用同一把 API Key。

主要函式：
  - list_style_names()         取得所有可選風格（內建 + 自訂）
  - build_style_prompt()       依風格 + 保留程度 + 補充描述組出提示詞
  - stylize_image()            丟一張圖 + 風格名稱，回傳轉換後的圖
  - stylize_with_description() 丟一張圖 + 自己寫的風格描述，回傳轉換後的圖
"""

import base64
import io
import json
import os
import time

import requests
from PIL import Image

BASE_HOST = "https://www.iai.nkust.edu.tw/aihub"
DEFAULT_MODEL = "Pic-large"
DEFAULT_SIZE = "1024x1024"

_HERE = os.path.dirname(os.path.abspath(__file__))
CUSTOM_STYLES_PATH = os.path.join(_HERE, "custom_styles.json")


# ---------------------------------------------------------------------------
# 風格預設清單
#
# key：顯示在下拉選單上的中文名稱
# value：送給生圖模型的英文風格描述（英文對生圖模型的效果通常比較穩定）
#
# 想新增風格不用改這裡：在同資料夾建立 custom_styles.json（格式見 README），
# 重新啟動 ComfyUI 就會出現在下拉選單裡；同名的話會覆蓋內建的設定。
# ---------------------------------------------------------------------------

BUILTIN_STYLES = {
    "日系動漫": (
        "Japanese anime illustration style: clean bold line art, cel shading with flat "
        "color areas and crisp shadow edges, vibrant saturated colors, large expressive "
        "eyes for any people, soft painted anime-style background"
    ),
    "水彩畫": (
        "traditional watercolor painting: soft translucent washes of color, visible paper "
        "texture, gentle color bleeding at the edges, light and airy feel, loose brushwork, "
        "white paper showing through in highlights"
    ),
    "油畫": (
        "classical oil painting on canvas: rich thick impasto brushstrokes, visible canvas "
        "texture, deep warm colors, painterly blending, dramatic museum-quality lighting"
    ),
    "鉛筆素描": (
        "graphite pencil sketch on white paper: monochrome, fine hatching and cross-hatching "
        "for shading, visible pencil strokes, hand-drawn artist sketchbook look, no color"
    ),
    "3D 卡通": (
        "stylized 3D animated movie look: smooth rounded shapes, soft global illumination, "
        "subsurface scattering on skin, slightly exaggerated cute proportions, polished CG "
        "render, cheerful colors"
    ),
    "像素藝術": (
        "retro 16-bit pixel art: visible square pixels, limited color palette, crisp hard "
        "edges with no anti-aliasing, classic video game sprite aesthetic"
    ),
    "賽博龐克": (
        "cyberpunk aesthetic: neon pink and cyan lighting, night-time atmosphere, glowing "
        "signs and holographic accents, high contrast, rain-slick reflective surfaces, "
        "futuristic high-tech details"
    ),
    "中國水墨": (
        "traditional Chinese ink wash painting (shui-mo): black ink on rice paper, expressive "
        "brush strokes with varying ink density, generous empty space, subtle light color "
        "accents, elegant minimalist composition"
    ),
    "浮世繪": (
        "Japanese ukiyo-e woodblock print: bold flat outlines, flat areas of muted color, "
        "traditional patterns, visible paper grain, Edo-period printmaking look"
    ),
    "普普藝術": (
        "pop art style: bold saturated primary colors, thick black outlines, halftone dot "
        "patterns, high contrast, retro 1960s comic print look"
    ),
    "美式漫畫": (
        "American comic book style: heavy black ink outlines, dynamic shading with hatching, "
        "bold colors, halftone texture, dramatic comic panel look"
    ),
    "黏土動畫": (
        "claymation stop-motion style: everything looks sculpted from modeling clay, visible "
        "fingerprints and soft clay texture, rounded handmade shapes, miniature set lighting"
    ),
    "復古底片": (
        "vintage 1970s film photograph: warm faded colors, visible film grain, slight light "
        "leaks, soft contrast, nostalgic analog camera look"
    ),
    "低多邊形": (
        "low poly 3D art: the whole scene built from flat-shaded triangular facets, "
        "geometric simplified forms, clean gradient colors, minimal modern look"
    ),
    "彩繪玻璃": (
        "stained glass window art: the image divided into pieces of colored glass separated "
        "by thick dark lead lines, glowing translucent jewel-tone colors, light shining through"
    ),
}

# 保留程度：這個 AIHub edits 端點沒有可以直接調整的 strength / denoise 參數，
# 所以「保留多少原圖」只能靠提示詞的措辭來引導。效果不會像本地 KSampler 的
# denoise 那麼精準，但三段的差異在實測上通常還是看得出來。
PRESERVE_HIGH = "高（盡量維持原圖構圖）"
PRESERVE_MEDIUM = "中（保留主體，風格明顯）"
PRESERVE_LOW = "低（大膽重繪）"
PRESERVE_LEVELS = [PRESERVE_HIGH, PRESERVE_MEDIUM, PRESERVE_LOW]

_PRESERVE_INSTRUCTIONS = {
    PRESERVE_HIGH: (
        "Keep the original image's composition, subject positions, poses, facial features, "
        "proportions, and camera angle exactly the same. Only change the rendering style — "
        "do not add, remove, or move any objects."
    ),
    PRESERVE_MEDIUM: (
        "Keep the same main subjects, their poses, and the overall composition recognizable, "
        "but fully commit to the new style; small details and textures may be reinterpreted "
        "to fit the style."
    ),
    PRESERVE_LOW: (
        "Use the original image as loose inspiration: keep the main subject and the general "
        "idea of the scene, but freely reinterpret the composition, details, and background "
        "to make the new style as strong and expressive as possible."
    ),
}


def _load_custom_styles(path: str = CUSTOM_STYLES_PATH) -> dict:
    """讀取 custom_styles.json。檔案不存在或格式錯誤就回傳空 dict，
    不讓整個套件因為一個設定檔寫錯而載入失敗。"""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        print(f"[Style] 警告：custom_styles.json 讀取失敗，略過自訂風格。錯誤原因：{e}")
        return {}
    if not isinstance(data, dict):
        print("[Style] 警告：custom_styles.json 最外層應該是 {風格名稱: 風格描述} 的物件，略過自訂風格")
        return {}
    valid = {}
    for name, desc in data.items():
        if isinstance(name, str) and name.strip() and isinstance(desc, str) and desc.strip():
            valid[name.strip()] = desc.strip()
        else:
            print(f"[Style] 略過格式不正確的自訂風格：{name!r}")
    return valid


def get_all_styles() -> dict:
    """內建風格 + 自訂風格（自訂的同名會覆蓋內建的）。"""
    styles = dict(BUILTIN_STYLES)
    styles.update(_load_custom_styles())
    return styles


def list_style_names() -> list:
    return list(get_all_styles().keys())


def build_style_prompt(style_description: str, preserve_level: str = PRESERVE_MEDIUM, extra_prompt: str = "") -> str:
    """組出送給圖生圖端點的完整提示詞。"""
    preserve = _PRESERVE_INSTRUCTIONS.get(preserve_level, _PRESERVE_INSTRUCTIONS[PRESERVE_MEDIUM])
    prompt = (
        f"Redraw this entire image in the following art style: {style_description}. "
        f"{preserve} "
        f"Apply the style consistently to the whole image — subjects and background alike — "
        f"so it looks like one coherent artwork, not a filter pasted on top of a photo. "
        f"Do not add any text, watermark, signature, or border."
    )
    if extra_prompt and extra_prompt.strip():
        prompt += f" Additional requirements from the user: {extra_prompt.strip()}"
    return prompt


def build_img2img_prompt(style_description: str, extra_prompt: str = "") -> str:
    """給「文字生圖模型做圖生圖」用的提示詞（例如 FLUX schnell、SDXL）。

    這類模型看不到原圖，只看得到文字，所以不能用「把這張圖重畫成…」這種指令句，
    只放風格描述本身；保留多少原圖改由 denoise 控制（見 comfy_backend.py）。"""
    prompt = f"{style_description.strip().rstrip('.')}, the whole image consistently rendered in this style, high quality"
    if extra_prompt and extra_prompt.strip():
        prompt += f", {extra_prompt.strip()}"
    return prompt


# ---------------------------------------------------------------------------
# API 呼叫
# ---------------------------------------------------------------------------

def _pil_to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def _call_edits_api(
    api_key: str,
    image: Image.Image,
    prompt: str,
    model: str = DEFAULT_MODEL,
    size: str = DEFAULT_SIZE,
    max_retries: int = 2,
) -> Image.Image:
    """呼叫 AIHub 的 /v1/images/edits（圖生圖）。格式跟 VPP 的 _call_edits_api 一致，
    另外加上簡單的重試：生圖服務偶爾會回 5xx 或逾時，重試一次通常就會過。"""
    url = f"{BASE_HOST}/v1/images/edits"
    headers = {"Authorization": f"Bearer {api_key}"}
    image_bytes = _pil_to_png_bytes(image)

    last_error = None
    for attempt in range(1, max_retries + 1):
        files = {
            "image": ("input.png", image_bytes, "image/png"),
            "model": (None, model.encode("utf-8")),
            "prompt": (None, prompt.encode("utf-8")),
            "n": (None, b"1"),
            "size": (None, size.encode("utf-8")),
        }
        try:
            resp = requests.post(url, headers=headers, files=files, timeout=120)
            if resp.status_code == 401:
                # Key 錯了重試也沒用，直接回報
                raise RuntimeError("AIHub API Key 無效或已過期（401），請確認 api_key 欄位")
            if resp.status_code != 200:
                last_error = f"狀態碼 {resp.status_code}：{resp.text[:300]}"
                print(f"[Style] 第 {attempt} 次圖生圖失敗，{last_error}")
                time.sleep(1.5)
                continue

            data = resp.json()
            item = data["data"][0]
            b64 = item.get("b64_json")
            if b64:
                img_bytes = base64.b64decode(b64.split(",")[-1])
            elif item.get("url"):
                img_bytes = requests.get(item["url"], timeout=30).content
            else:
                last_error = f"伺服器回應裡沒有圖片：{str(data)[:300]}"
                print(f"[Style] 第 {attempt} 次：{last_error}")
                continue
            return Image.open(io.BytesIO(img_bytes)).convert("RGB")
        except RuntimeError:
            raise
        except Exception as e:
            last_error = str(e)
            print(f"[Style] 第 {attempt} 次圖生圖發生錯誤：{e}")
            time.sleep(1.5)

    raise RuntimeError(f"風格轉換失敗（已重試 {max_retries} 次）：{last_error}")


def _match_size(result: Image.Image, original: Image.Image) -> Image.Image:
    """把輸出圖調整回原圖的尺寸與比例。生圖端點通常只輸出固定尺寸（例如正方形），
    原圖如果是直式／橫式，直接縮放會變形，所以先依原圖比例從中間裁切，再縮放。"""
    ow, oh = original.size
    rw, rh = result.size
    target_ratio = ow / oh
    current_ratio = rw / rh
    if abs(current_ratio - target_ratio) > 0.01:
        if current_ratio > target_ratio:
            new_w = int(rh * target_ratio)
            left = (rw - new_w) // 2
            result = result.crop((left, 0, left + new_w, rh))
        else:
            new_h = int(rw / target_ratio)
            top = (rh - new_h) // 2
            result = result.crop((0, top, rw, top + new_h))
    return result.resize((ow, oh), Image.LANCZOS)


def _pad_to_square(img: Image.Image) -> Image.Image:
    """非正方形的輸入圖先補邊成正方形再送出，避免生圖端點自己把圖壓扁或裁掉主體；
    補邊用原圖邊緣的平均色，比補純黑／純白更不容易被模型畫成畫框。"""
    w, h = img.size
    if w == h:
        return img
    side = max(w, h)
    edge = img.resize((1, 1), Image.BOX).getpixel((0, 0))
    canvas = Image.new("RGB", (side, side), edge)
    canvas.paste(img, ((side - w) // 2, (side - h) // 2))
    return canvas


def _unpad_from_square(result: Image.Image, original: Image.Image) -> Image.Image:
    """把 _pad_to_square 補上去的邊裁掉，回到原圖比例。"""
    ow, oh = original.size
    if ow == oh:
        return result
    rw, rh = result.size
    if ow > oh:
        content_h = int(rh * oh / ow)
        top = (rh - content_h) // 2
        return result.crop((0, top, rw, top + content_h))
    content_w = int(rw * ow / oh)
    left = (rw - content_w) // 2
    return result.crop((left, 0, left + content_w, rh))


def stylize_with_description(
    image: Image.Image,
    style_description: str,
    api_key: str,
    preserve_level: str = PRESERVE_MEDIUM,
    extra_prompt: str = "",
    match_input_size: bool = True,
    model: str = DEFAULT_MODEL,
    size: str = DEFAULT_SIZE,
    generator=None,
) -> dict:
    """用任意一段風格描述轉換圖片。回傳 {"image": PIL.Image, "prompt_used": str}。

    generator：選填。不給就用 AIHub 生圖（需要 api_key）；給一個
    「(PIL.Image, 提示詞, **風格資訊) -> PIL.Image」的函式，就改用它生圖，例如
    comfy_backend.ComfyUIBackend.generate（DGX 上的本地 ComfyUI）。
    風格資訊會用關鍵字參數傳入：style_description、preserve_level、extra_prompt，
    讓生圖端可以自己決定要用編輯指令還是圖生圖（denoise）的方式。"""
    if not style_description or not style_description.strip():
        raise ValueError("請輸入風格描述")

    prompt = build_style_prompt(style_description, preserve_level, extra_prompt)
    original = image.convert("RGB")

    if generator is not None:
        # 本地 ComfyUI（圖片編輯模型或圖生圖）都會維持原圖比例，不需要補邊
        result = generator(
            original, prompt,
            style_description=style_description, preserve_level=preserve_level, extra_prompt=extra_prompt,
        ).convert("RGB")
    else:
        if not api_key or not api_key.strip():
            raise ValueError("請輸入 AIHub API Key")
        # AIHub 端點只輸出正方形：補邊成正方形再送出、拿回來再裁回原圖比例，
        # 避免直式／橫式照片被壓扁
        result = _call_edits_api(api_key.strip(), _pad_to_square(original), prompt, model=model, size=size)
        result = _unpad_from_square(result, original)

    # match_input_size 決定「像素尺寸」要不要縮放成跟原圖一模一樣
    if match_input_size:
        result = _match_size(result, original)

    return {"image": result, "prompt_used": prompt}


def stylize_image(
    image: Image.Image,
    style_name: str,
    api_key: str,
    preserve_level: str = PRESERVE_MEDIUM,
    extra_prompt: str = "",
    match_input_size: bool = True,
    model: str = DEFAULT_MODEL,
    size: str = DEFAULT_SIZE,
    generator=None,
) -> dict:
    """用預設風格（下拉選單上的名稱）轉換圖片。generator 說明見 stylize_with_description。"""
    styles = get_all_styles()
    if style_name not in styles:
        raise ValueError(f"找不到風格「{style_name}」，可用的風格：{'、'.join(styles.keys())}")
    return stylize_with_description(
        image, styles[style_name], api_key,
        preserve_level=preserve_level, extra_prompt=extra_prompt,
        match_input_size=match_input_size, model=model, size=size,
        generator=generator,
    )
