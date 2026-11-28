# 圖片風格轉換 API

讓別人用**你發的 API Key** 上傳一張圖片、選擇風格，取回轉換後的圖片。
風格清單、提示詞跟 ComfyUI 的「風格轉換（選擇風格）」節點共用同一份 `style_pipeline.py`。

生圖可以二選一（`.env` 的 `GEN_BACKEND`）：

```
GEN_BACKEND=comfyui   使用者 ──(你發的 Key)──→ 這個服務 ──→ DGX 上的 ComfyUI（本地模型，不花 API 額度）
GEN_BACKEND=aihub     使用者 ──(你發的 Key)──→ 這個服務 ──→ AIHub 雲端 API（用你的 AIHub Key）
```

- 串接方只拿得到你發的 Key，碰不到 ComfyUI、也看不到你的 AIHub Key
- 每把 Key 有每分鐘限流、每日額度，可以隨時停用
- 附一個網頁（打開網址就能用），也有自動產生的 API 文件給工程師串接

---

## 零、用 DGX 本地生圖（GEN_BACKEND=comfyui）

服務跟 ComfyUI 都跑在 DGX 上，ComfyUI 只開給本機，對外只開這個 API 服務。

```
網際網路 ──→ DGX:8000（這個 API 服務，有 Key 驗證）──→ 127.0.0.1:8188（ComfyUI，外面連不到）
```

### A. 用 DGX 上現有的 FLUX schnell（直接可用）

`workflows/flux_schnell_img2img.json` 是照 `models/checkpoints/flux1-schnell-fp8.safetensors` 做好的圖生圖工作流，
不用自己在 ComfyUI 裡做、也不用匯出。FLUX.1 schnell 是 **Apache 2.0 授權，可以對外提供服務**。

運作方式：原圖 → 加噪 → FLUX schnell 依風格描述重畫 4 步 → 輸出。
「保留原圖程度」控制加多少噪（denoise）：

| 保留程度 | 預設 denoise | 效果 |
|---|---|---|
| 高 | 0.55 | 構圖、人物幾乎不變，風格較淡 |
| 中 | 0.70 | 主體還在，風格明顯（預設） |
| 低 | 0.85 | 只保留大致構圖跟顏色，大幅重畫 |

這是起始值，**請先用自己的圖測過再調**（見下面步驟 3）。

#### 步驟

1. 把整個 `style_api` 資料夾放到 DGX 上（例如 `~/my_model/style_api`），安裝套件：
   ```bash
   cd ~/my_model/style_api
   pip install -r requirements.txt
   ```
2. 確認 ComfyUI 有在跑，而且只開給本機（`--listen 127.0.0.1`，見下方「ComfyUI 只開給本機」）
3. 檢查工作流，並用一張照片跑三種保留程度的比較圖：
   ```bash
   python comfy_backend.py workflows/flux_schnell_img2img.json
   python comfy_backend.py workflows/flux_schnell_img2img.json --test 照片.jpg --all-levels
   ```
   打開產生的 `test_levels.png`（原圖／高／中／低並排）。覺得風格太淡就把數字調高，原圖跑掉太多就調低，
   可以直接在指令上試：`--denoise-high 0.5 --denoise-medium 0.65 --denoise-low 0.8`，
   也可以換風格試：`--style 日系動漫`
4. 把調好的數字寫進 `.env`：
   ```
   GEN_BACKEND=comfyui
   COMFYUI_URLS=http://127.0.0.1:8188
   COMFYUI_WORKFLOW=workflows/flux_schnell_img2img.json
   DENOISE_HIGH=0.55
   DENOISE_MEDIUM=0.7
   DENOISE_LOW=0.85
   ```
5. 照下面「一、架設」發 Key、啟動服務

#### FLUX schnell 圖生圖的限制

- **風格強度跟保留原圖是此消彼長**：denoise 低→像原圖但風格淡；高→風格強但人臉、構圖容易跑掉。
  這是圖生圖的本質，沒辦法兩者都要
- **額外要求（extra_prompt）建議用英文**：FLUX 的文字編碼器對英文理解最好，中文效果會打折扣
- 想要「風格很強、構圖又不跑」，就要換成下面 B 的圖片編輯模型

### B. 升級：改用圖片編輯模型（效果更好）

圖片編輯模型是「看著原圖、照文字指令改」，不是加噪重畫，所以能做到畫風完全換掉、構圖跟人物還維持不變。
推薦 **Qwen-Image-Edit-2511**（Apache 2.0，可以對外提供服務）。
（FLUX.1 Kontext [dev] 效果也好，但它是非商用授權，拿來對外服務需要另外取得商用授權。）

1. 更新 ComfyUI，打開「範本 / Templates」搜尋 **Qwen-Image-Edit-2511**，照提示下載模型（約數十 GB）
2. 先在 ComfyUI 裡手動跑一次，確認能出圖
3. 改三個地方：
   - **正向提示詞**欄位整個改成 `{{STYLE_PROMPT}}`（注意：跟 FLUX 用的 `{{STYLE_DESC}}` 不同，
     這個會填入完整的「改成某風格、構圖不變」指令）
   - **只留一個「載入圖片」節點**；一定要留多個的話，把放使用者圖片的那個標題改成 `INPUT_IMAGE`
   - **只留一個輸出節點**，建議用「預覽圖片」；有多個的話把要的那個標題改成 `OUTPUT`
   （節點標題：在節點上按右鍵 →「標題 / Title」）
4. ComfyUI 選單 →「匯出 (API)」/「Export (API)」，存成 `workflows/style_edit.json`
   （要用「匯出 (API)」，不是一般儲存；用錯的話檢查指令會直接告訴你）
5. `python comfy_backend.py workflows/style_edit.json --test 照片.jpg` 測試
6. `.env` 改成 `COMFYUI_WORKFLOW=workflows/style_edit.json`，重啟服務

`workflows/example_qwen_image_edit_2511.json` 是參考範例，展示改好後大概的樣子，
但節點參數會隨 ComfyUI 版本不同，請以你自己匯出的為準。

### ComfyUI 只開給本機

啟動 ComfyUI 時用 `--listen 127.0.0.1`（不要用 `--listen 0.0.0.0`）。
ComfyUI 本身沒有任何驗證，開到外網等於任何人都能拿你的 GPU 跑任意工作流。

### 多張 GPU（DGX A100 / H100 這類多卡機器）

DGX Spark 只有一顆 GPU，開一個 ComfyUI 就好，這段可以跳過。

多卡機器可以每張卡各開一個 ComfyUI，網址用逗號列出，服務會把請求分給手上工作最少的那台，
某台掛掉會自動跳過 30 秒、改送別台：

```bash
python main.py --listen 127.0.0.1 --port 8188 --cuda-device 0
python main.py --listen 127.0.0.1 --port 8189 --cuda-device 1
```

```
COMFYUI_URLS=http://127.0.0.1:8188,http://127.0.0.1:8189
MAX_CONCURRENT=8    # 大約設成 ComfyUI 數量 × 2
```

### 維護

- 使用者上傳的圖會存在 `ComfyUI/input/style_api/`，不會自動刪除，定期清掉這個資料夾即可
- `GET /health` 可以看到 ComfyUI 連不連得上、排隊幾張

---

## 一、架設（伺服器端，你自己做）

### 1. 安裝

需要 Python 3.10 以上。

```bash
cd style_api
pip install -r requirements.txt
```

### 2. 設定 `.env`

把 `.env.example` 複製一份改名成 `.env`。

- 用 DGX 本地生圖：照上面「零」的步驟設定 `GEN_BACKEND=comfyui`
- 用 AIHub：設定 `GEN_BACKEND=aihub`、`AIHUB_API_KEY=你的AIHub金鑰`

其他設定（限流、同時處理數量、檔案大小上限…）都有預設值，要改再改。

### 3. 發 Key 給別人

```bash
python manage_keys.py create "客戶A"                # 每日額度預設 100 張
python manage_keys.py create "客戶B" --quota 500    # 自訂每日額度
```

Key 只會顯示這一次，直接複製給對方。其他管理指令：

```bash
python manage_keys.py list                  # 列出所有 Key 跟今天用量
python manage_keys.py disable <key_id>      # 停用（立即生效）
python manage_keys.py enable <key_id>       # 重新啟用
python manage_keys.py quota <key_id> 300    # 改每日額度
```

`key_id` 是 `list` 第一欄那串 10 碼代號，不是 Key 本身。

### 4. 啟動

```bash
uvicorn app:app --host 0.0.0.0 --port 8000
```

- 網頁：http://localhost:8000
- API 文件（給串接的工程師看）：http://localhost:8000/docs

### 5. 讓外面連得到

在自己電腦上跑，只有自己連得到。要給別人用，擇一：

- **DGX 在學校／公司內網**：請網管把 DGX 的 8000 port 開給需要的人，或用 Cloudflare Tunnel 開一個公開網址（不用開防火牆）
- **臨時測試**：用 [ngrok](https://ngrok.com/) 把 8000 port 開一個公開網址
- **用 AIHub 後端時**：生圖在 AIHub 那邊跑，可以架在任何便宜的雲端主機（Render、Railway、GCP…），不需要 GPU

正式上線請務必走 **HTTPS**，否則 API Key 會在網路上明碼傳送。

---

## 二、使用（給拿到 Key 的人）

### 方法 A：網頁

打開服務網址，貼上 Key → 上傳圖片 → 點選風格 → 開始轉換 → 下載。

### 方法 B：API

所有請求的 Header 都要帶：

```
Authorization: Bearer sk_style_xxxxxxxx
```

#### 查詢可用風格

```bash
curl https://你的網址/v1/styles
```

| id | 風格 | id | 風格 |
|---|---|---|---|
| `anime` | 日系動漫 | `ukiyoe` | 浮世繪 |
| `watercolor` | 水彩畫 | `pop_art` | 普普藝術 |
| `oil_painting` | 油畫 | `comic` | 美式漫畫 |
| `pencil_sketch` | 鉛筆素描 | `claymation` | 黏土動畫 |
| `3d_cartoon` | 3D 卡通 | `vintage_film` | 復古底片 |
| `pixel_art` | 像素藝術 | `low_poly` | 低多邊形 |
| `cyberpunk` | 賽博龐克 | `stained_glass` | 彩繪玻璃 |
| `chinese_ink` | 中國水墨 | | |

#### 同步轉換（最簡單，直接拿到圖）

```bash
curl -X POST https://你的網址/v1/stylize \
  -H "Authorization: Bearer sk_style_xxxxxxxx" \
  -F "image=@photo.jpg" \
  -F "style=watercolor" \
  -F "preserve=medium" \
  --max-time 180 \
  -o result.png
```

| 欄位 | 必填 | 說明 |
|---|---|---|
| `image` | ✅ | 圖片檔，JPG / PNG / WebP，10 MB 以內 |
| `style` | ✅ | 風格 id（也接受中文名稱） |
| `preserve` | | `high` 只換畫風 / `medium` 預設 / `low` 大膽重繪 |
| `extra_prompt` | | 額外要求，最多 300 字，例如「背景改成夜晚」 |
| `match_input_size` | | `true`（預設）輸出跟原圖同尺寸 |

轉換通常要 10–60 秒，HTTP 逾時請設 180 秒以上。

#### 非同步轉換（適合自己做前端、顯示進度）

```bash
# 1. 送出，立刻拿到 job_id
curl -X POST https://你的網址/v1/jobs \
  -H "Authorization: Bearer sk_style_xxxxxxxx" \
  -F "image=@photo.jpg" -F "style=anime"
# → {"job_id": "job_abc123", "status": "queued", ...}

# 2. 每 2–3 秒查一次，直到 status 變成 succeeded 或 failed
curl https://你的網址/v1/jobs/job_abc123 -H "Authorization: Bearer sk_style_xxxxxxxx"

# 3. 下載結果
curl https://你的網址/v1/jobs/job_abc123/image -H "Authorization: Bearer sk_style_xxxxxxxx" -o result.png
```

結果保留 24 小時。

#### Python 範例

```python
import requests

resp = requests.post(
    "https://你的網址/v1/stylize",
    headers={"Authorization": "Bearer sk_style_xxxxxxxx"},
    files={"image": open("photo.jpg", "rb")},
    data={"style": "anime", "preserve": "high"},
    timeout=180,
)
if resp.ok:
    open("result.png", "wb").write(resp.content)
    print("今日剩餘：", resp.headers["X-Quota-Remaining"])
else:
    print(resp.json()["error"])
```

#### 查詢今天的用量

```bash
curl https://你的網址/v1/usage -H "Authorization: Bearer sk_style_xxxxxxxx"
```

#### 錯誤格式

所有錯誤都是 `{"error": {"code": "...", "message": "..."}}`：

| HTTP | code | 意思 |
|---|---|---|
| 401 | `missing_api_key` / `invalid_api_key` | 沒帶 Key、Key 錯誤或已停用 |
| 400 | `invalid_style` / `invalid_image` / `invalid_preserve` | 參數錯誤 |
| 413 | `file_too_large` | 圖片超過大小上限 |
| 429 | `rate_limited` / `quota_exceeded` | 太頻繁／今日額度用完 |
| 502 | `upstream_error` | 生圖服務暫時失敗（**不扣額度**），稍後重試 |
| 503 | `service_not_configured` | 伺服器端設定有問題（看服務啟動時終端機印的警告） |

> ⚠️ **串接方請從自己的後端呼叫**，不要把 Key 寫在網頁前端的 JavaScript 裡，否則任何人打開瀏覽器開發者工具就能看到。

---

## 三、補充

- **新增風格**：把 `custom_styles.example.json` 複製成 `custom_styles.json` 照格式加，重啟服務即可（跟 ComfyUI 節點的做法一樣）。自訂風格的 id 就是它的中文名稱。
- **用量紀錄**：每次呼叫都記在 `usage.jsonl`，之後要計費、對帳用這個檔。服務重啟不會讓每日額度歸零。
- **Key 安全**：`api_keys.json` 只存雜湊值，就算檔案外流也拿不到能用的 Key。
- **成本**：AIHub 後端時，所有人的用量都是花你的 AIHub 額度，開放前請確認 AIHub 使用條款允許轉提供服務；
  DGX 後端則是用你們的 GPU 時間，如果 DGX 是學校／單位共用的，對外開放前也請先跟管理者確認。
- **速度**：DGX 本地生圖一次只跑一張（每台 ComfyUI），其他人會排隊。FLUX schnell 只跑 4 步，是最快的選項之一；
  實際每張幾秒，請用 `--test` 的計時看你機器的數字。
- **限制**：非同步任務的狀態存在記憶體，服務重啟時正在跑的任務會遺失（不會重複扣額度）。用量大時可以再改成 Redis 佇列。
