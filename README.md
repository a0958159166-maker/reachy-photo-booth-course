# Reachy AI 變身攝影棚

> 系統分析與設計

跟機器人 Reachy 聊兩句、拍一張照，系統就把你畫成浮世繪、水墨畫、賽博龐克等 15 種畫風的作品，手機掃 QR code 直接帶走。

---

## 作業 1：組員與專題介紹

### 組員

| 角色 | 姓名 | 學號 |
|---|---|---|
| 組長 | 顏億安 | C113118128 |
| 組員 | 吳翊詳 | C113118125 |
| 組員 | 陳品旭 | C113118138 |
| 組員 | 黃紹宸 | C113118206 |

### 專題題目

**Reachy AI 變身攝影棚：結合對話機器人與 AI 風格轉換的互動拍照系統**

### 專題內容

一般活動的拍照亭只會按快門，等照片很無聊，想帶走照片還要加好友、留資料。我們以 NVIDIA 的開源範例 [spark-reachy-photo-booth](https://github.com/NVIDIA/spark-reachy-photo-booth) 為基礎，在一台 NVIDIA DGX Spark 上打造一個「AI 版大頭貼機」：

- **會聊天的攝影師**：機器人 Reachy 用語音和使用者對話，問想要什麼畫風；沒有麥克風時，也可以在操作面板點按鈕代替說話。
- **AI 拍照變身（核心功能）**：螢幕倒數拍照，拍完先秀 4 秒彩色原圖，再交給自建的風格 API（ComfyUI）轉成 15 種畫風之一。
- **等待不無聊**：生圖時顯示像素動畫和該畫風的冷知識卡。
- **看得懂**：Reachy 說英文，螢幕即時顯示中文電影式字幕。
- **掃碼帶走**：作品產生 QR code，手機用 4G 也能掃，不用加好友或留資料；錯過的人可以在待機輪播補掃。
- **不上雲**：語音辨識、語言模型、語音合成、生圖全部在同一台 DGX Spark 上運算。

**我們在原版範例上新增或修改的部分**

| 項目 | 原版範例 | 我們的改造 |
|---|---|---|
| 生圖 | FLUX 影像編輯模型 | 自建風格 API，15 種畫風 |
| 語言 | 英文字幕 | 即時中文電影式字幕 |
| 拍照 | 直接拍 | 螢幕倒數＋彩色原圖預覽 |
| 等待 | 像素動畫 | 加上畫風小知識卡 |
| 取得作品 | 只能內網掃 QR | 手機 4G 可掃（Cloudflare 通道）＋作品輪播補掃 |
| 部署 | 手動多步驟 | 一鍵安裝 `setup.sh`、一鍵啟動 `booth-start` |

文件：[hw3.md 需求分析與使用案例](hw3.md)｜[hw4.md UML 類別圖、循序圖、活動圖](hw4.md)｜安裝與部署方式請見本頁最下方

---

## 作業 2：分工、甘特圖與 PERT/CPM

### 個別組員任務

| 姓名 | 負責項目 | 主要產出 |
|---|---|---|
| 顏億安（組長） | 專案管理、系統架構、DGX 部署 | 架構圖、一鍵安裝與啟動腳本、部署測試 |
| 吳翊詳 | AI 風格 API 與生圖流程 | ComfyUI 工作流程、15 種畫風、QR 下載連結 |
| 陳品旭 | 前端介面設計 | 倒數、彩色預覽、等待畫面、字幕、作品輪播 |
| 黃紹宸 | 需求分析、UML 文件、測試與報告 | hw3、hw4、測試紀錄、簡報與展示影片 |

> 請依組內實際分工修改。

### 甘特圖

> 11 月起的項目照實際開發紀錄填寫；10 月的分析設計階段為規劃時程，請依實際情況調整。

```mermaid
gantt
    title Reachy AI 變身攝影棚 專題時程（10/1–12/21）
    dateFormat YYYY-MM-DD
    axisFormat %m/%d

    section 規劃與分析
    主題發想與需求訪談           :a1, 2026-10-01, 10d
    功能與非功能需求（hw3）      :a2, after a1, 10d
    UML 設計（hw4）             :a3, 2026-10-15, 21d

    section 環境與核心
    研究 NVIDIA 範例、DGX 環境   :b1, 2026-10-20, 18d
    風格 API（ComfyUI）建置      :b2, 2026-10-25, 21d
    打包上 GitHub、一鍵安裝      :b3, 2026-11-10, 5d

    section 功能開發
    中文字幕與倒數拍照           :c1, 2026-11-14, 3d
    4G QR 分享（Cloudflare）     :c2, 2026-11-15, 2d
    最近作品輪播                 :c3, 2026-11-16, 2d
    效能與記憶體量測             :c4, 2026-11-17, 1d
    等待畫面與彩色預覽           :c5, 2026-11-19, 2d

    section 部署與測試
    新 DGX 部署與現場測試        :d1, 2026-11-23, 5d
    記者會展示                   :milestone, m1, 2026-11-30, 0d

    section 報告與結案
    課堂報告（3 分鐘）           :milestone, m2, 2026-12-01, 0d
    文件整理與維護               :e1, 2026-12-01, 20d
    專題結束                     :milestone, m3, 2026-12-21, 0d
```

### PERT / CPM 圖

> 工期為規劃時的估計值（單位：天）。

| 代號 | 工作項目 | 工期 | 前置作業 | ES | EF | LS | LF | 寬裕時間 |
|---|---|---|---|---|---|---|---|---|
| A | 需求分析 | 10 | — | 0 | 10 | 0 | 10 | **0** |
| B | 系統設計（UML） | 10 | A | 10 | 20 | 28 | 38 | 18 |
| C | 環境建置（DGX、Docker） | 14 | A | 10 | 24 | 10 | 24 | **0** |
| D | 風格 API 建置 | 14 | C | 24 | 38 | 24 | 38 | **0** |
| E | 中文字幕與倒數 | 5 | C | 24 | 29 | 27 | 32 | 3 |
| F | 4G QR 分享 | 4 | C | 24 | 28 | 34 | 38 | 10 |
| G | 等待畫面與作品輪播 | 6 | E | 29 | 35 | 32 | 38 | 3 |
| H | 系統整合 | 5 | B, D, F, G | 38 | 43 | 38 | 43 | **0** |
| I | 部署與測試 | 5 | H | 43 | 48 | 43 | 48 | **0** |
| J | 報告與展示 | 4 | I | 48 | 52 | 48 | 52 | **0** |

**要徑（Critical Path）：A → C → D → H → I → J，總工期 52 天。**
風格 API 建置（D）在要徑上，延遲就會直接拖慢整個專題；介面相關的 E、G 只有 3 天寬裕時間，也要留意。

```mermaid
flowchart LR
    S(["開始"]) --> A
    A["A 需求分析<br/>10 天<br/>ES 0｜EF 10<br/>LS 0｜LF 10"]
    B["B 系統設計 UML<br/>10 天<br/>ES 10｜EF 20<br/>LS 28｜LF 38"]
    C["C 環境建置<br/>14 天<br/>ES 10｜EF 24<br/>LS 10｜LF 24"]
    D["D 風格 API 建置<br/>14 天<br/>ES 24｜EF 38<br/>LS 24｜LF 38"]
    E["E 中文字幕與倒數<br/>5 天<br/>ES 24｜EF 29<br/>LS 27｜LF 32"]
    F["F 4G QR 分享<br/>4 天<br/>ES 24｜EF 28<br/>LS 34｜LF 38"]
    G["G 等待畫面與輪播<br/>6 天<br/>ES 29｜EF 35<br/>LS 32｜LF 38"]
    H["H 系統整合<br/>5 天<br/>ES 38｜EF 43<br/>LS 38｜LF 43"]
    I["I 部署與測試<br/>5 天<br/>ES 43｜EF 48<br/>LS 43｜LF 48"]
    J["J 報告與展示<br/>4 天<br/>ES 48｜EF 52<br/>LS 48｜LF 52"]
    T(["結束"])

    A --> B
    A --> C
    C --> D
    C --> E
    C --> F
    E --> G
    B --> H
    D --> H
    F --> H
    G --> H
    H --> I
    I --> J
    J --> T

    classDef crit fill:#E3EDCC,stroke:#3F6600,stroke-width:3px
    class A,C,D,H,I,J crit
    linkStyle 0,2,3,8,11,12,13 stroke:#3F6600,stroke-width:3px
```

綠色節點與粗線為要徑。

---

## 安裝與使用說明

這是 [NVIDIA spark-reachy-photo-booth](https://github.com/NVIDIA/spark-reachy-photo-booth) 的改造版，所有 AI 都跑在一台 **DGX Spark** 上，不用連雲端。主要差別：

- 生圖改用我們自己的**風格轉換 API**（ComfyUI＋開源圖像編輯模型），換風格時人臉和構圖都保得住；風格清單從 API 自動讀取，新增風格不用改程式
- 有**網頁操作面板**，點按鈕就能玩，不需要麥克風
- Reachy 說的英文會自動翻成**中文字幕**（用 DGX 上的語言模型，不用連網）
- 拍照前有**中文倒數**，拍完先秀 4 秒**彩色原圖**
- 生圖時有**像素動畫＋畫風小知識卡**
- **QR code 用手機 4G 也能掃**，連結 12 小時內有效；待機畫面會**輪播最近作品**，錯過的人可以補掃
- 沒有 Reachy 實體機器人也能跑（MuJoCo 模擬器）
- 三行指令安裝、一個指令開機

### 需要什麼

- NVIDIA **DGX Spark**（ARM64），硬碟至少空 200 GB，要能上網
- 一支 **USB 攝影機**、一個螢幕、喇叭（Reachy 會講話）
- **NVIDIA API Key**（`nvapi-` 開頭）：到 [build.nvidia.com](https://build.nvidia.com) 完成手機驗證，再到 [NGC](https://org.ngc.nvidia.com/setup/api-keys) 產生 Personal Key（勾 NGC Catalog）
- **Hugging Face token**（`hf_` 開頭）：到 [HF 設定頁](https://huggingface.co/settings/tokens) 產生 Read token
- **GitHub token**（repo 是 private 時才需要）：到 [GitHub token 設定頁](https://github.com/settings/personal-access-tokens) 產生，Repository access 勾這個 repo，Contents 選 Read and write

### 安裝（第一次，大約 1～2 小時）

在 DGX 開終端機，**一行一行**貼上執行：

```bash
cd ~ && git clone https://github.com/a0958159166-maker/reachy-photo-booth.git && cd reachy-photo-booth && ./scripts/setup.sh
source ~/.bashrc
booth-start --kiosk
```

過程中會停下來問你幾次，照著輸入就好（輸入時畫面不會顯示任何字，是正常的，貼完直接按 Enter）：

| 問什麼 | 輸入 |
| --- | --- |
| `Username for 'https://github.com'` | 你的 GitHub 帳號 |
| `Password for ...` | `<你的 GitHub token>` |
| 👉 貼上 NVIDIA API Key | `<你的 NVIDIA API Key>` |
| 👉 貼上 Hugging Face token | `<你的 HF token>` |
| `[sudo] password` | DGX 的登入密碼（安裝中文字型和 cloudflared 用） |

`setup.sh` 會自動做完這些事：建立設定檔、安裝中文字型和 cloudflared、登入 NVIDIA、建置所有映像檔、下載生圖模型、產生風格 API 的 Key、設定快捷指令。
7 步都要是 ✅。出現 ⚠️ 或 ❌ 就照提示處理，不要直接跳過。

**第一次開機**（`booth-start --kiosk`）要在 **DGX 自己的桌面**打開終端機執行，全螢幕面板才會出現在 DGX 的螢幕上。
第一次會下載語言模型和語音模型，[3/6] 會等很久（最多 60 分鐘），這是正常的。之後開機只要幾分鐘。

> ⚠️ 資料夾名稱一定要是 `reachy-photo-booth`，不要改。Docker 是用資料夾名稱認專案的，改了模型就會重新下載。

> 💡 **想省時間？** 如果別台 DGX 已經裝好了，可以在跑 setup.sh 之前先把生圖模型複製過來（`<舊DGX的IP>` 換成實際 IP）。語言和語音模型存在 Docker 裡，還是要重新下載。
>
> ```bash
> mkdir -p ~/reachy-photo-booth/models
> rsync -av --progress nkust@<舊DGX的IP>:~/reachy-photo-booth/models/ ~/reachy-photo-booth/models/
> ```

### 每次使用

```bash
booth-start --kiosk
```

等全部顯示 ✅，螢幕會自動開全螢幕操作面板。站到攝影機前按「開始」就能玩。可用記憶體低於 40 GB 時，`booth-start` 會自動請 ComfyUI 先釋放模型，讓語音和語言模型先載入。

| 指令 | 做什麼 |
| --- | --- |
| `booth-start` | 開機（加 `--kiosk` 順便開全螢幕面板） |
| `booth-reset` | 卡住、Reachy 不說話、按了沒反應時用 |
| `booth-status` | 看所有服務狀態和 QR code 網址 |
| `booth-stop` | 關機（公開通道也會一起關掉） |
| `booth-kiosk --autostart` | 設定登入桌面後自動開面板 |

### QR code 分享照片

在 `.env` 用 `SHARE_QR` 選擇：

- **`cloudflare`（預設）**：`booth-start` 會自動開一條 Cloudflare 公開通道（走 TCP），手機用 **4G 也能掃**。如果會場網路擋掉通道，會自動改用內網並顯示黃色提醒，拍照本身不受影響。
- **`lan`**：只走內網，手機要連跟 DGX **同一個網路**才掃得到。

[2/6] 會顯示這次 QR code 用的是哪一種。每次開機都會自動抓 DGX 目前的 IP，換網路不用手動改設定，`booth-stop && booth-start` 就好。

> 公開通道的網址每次開機都會換，重開後舊照片的 QR 就掃不開（輪播裡的舊作品會自動隱藏 QR）。展示結束記得 `booth-stop`。

### 更新到最新版

```bash
cd ~/reachy-photo-booth
booth-stop
git pull
./scripts/setup.sh
booth-start --kiosk
```

已經下載過的模型不會重新下載，通常幾分鐘就好。

**想退回穩定版**：`git checkout stable-20261119 && ./scripts/setup.sh && booth-start --kiosk`（加等待畫面之前的版本是 `stable-20261114`）。回到最新版：`git checkout main`，再跑一次 `./scripts/setup.sh`。

### 這台 DGX 已經有 ComfyUI 或風格 API 在跑？

拍照亭內建的 ComfyUI 要用 8188 port，風格 API 要用 8100 port。如果這台 DGX 已經有別的程式在用這兩個 port，就改成直接用現成的。在 `.env` 改這兩行：

```
STYLE_API_URL=http://host.docker.internal:8100
STYLE_API_KEY=sk_style_xxxx（現有風格 API 發給你的 Key）
```

改完 `booth-stop && booth-start`，[4/6] 會顯示「✅ 用這台機器現有的風格 API」。

### 兩種模式

在 `.env` 改 `BOOTH_MODE`：

- **`local`（預設）**：USB 攝影機插 DGX、DGX 接螢幕。展示用這個。
- **`remote`**：人不在 DGX 旁邊時，用筆電鏡頭遠端開發。
  1. `.env` 設 `BOOTH_MODE=remote`、`CAMERA_SOURCE=http://host.docker.internal:14748/video`
  2. 筆電裝 Python，執行 `pip install opencv-python`
  3. 把 `laptop/` 資料夾複製到筆電，用記事本打開 `start_booth.bat`，確認 `DGX_HOST` 是 DGX 的 IP
  4. **先**雙擊 `start_booth.bat`，在 DGX TUNNEL 視窗輸入密碼，**沒有任何訊息**才是成功
  5. DGX 執行 `booth-start`，筆電瀏覽器開 `http://<DGX IP>:8888/booth`

> 用 VS Code 遠端連 DGX 的話，VS Code 會自動轉送 9000、9010，跟 bat 搶 port。在 VS Code 按 Ctrl+Shift+P → `Open User Settings (JSON)`，加上：
>
> ```json
> "remote.portsAttributes": {
>   "9000": { "onAutoForward": "ignore" },
>   "9010": { "onAutoForward": "ignore" }
> }
> ```

改回 local 模式：

```bash
sed -i 's|^BOOTH_MODE=.*|BOOTH_MODE=local|; s|^CAMERA_SOURCE=.*|CAMERA_SOURCE=|' .env
```

### 架構

```
攝影機 → camera → tracker（偵測人）
操作面板 → remote-control（按鈕轉成語音訊息）
                 │
       ══ Redpanda 訊息佇列 ══
                 │
interaction-manager（狀態機、拍照倒數） ←→ agent（AI Agent）←→ llm（語言模型）
                                            │
                                            └→ style-api → comfyui（圖像編輯模型）
                 │
ui-server（字幕翻譯）→ ui（網頁）、text-to-speech（語音）、MinIO（存照片）
robot-controller（模擬器）、cloudflared（QR code 公開通道）
```

全部約 20 個 Docker 容器，彼此透過訊息佇列溝通。

### 常見問題

| 狀況 | 解法 |
| --- | --- |
| 第一次 booth-start 等很久 | 正常，在下載語言模型和語音模型。另開視窗用 `docker stats --no-stream llm` 看 NET I/O 有沒有在增加 |
| Reachy 一直重複同一句、說不出話 | 記憶體不夠。`free -g` 看可用記憶體，關掉別的程式後 `booth-reset` |
| 按開始沒反應 | `booth-reset` |
| 面板讀不到風格 | `docker compose logs agent \| grep styles` 看有沒有 `Loaded N styles`。沒有的話確認風格 API 有在跑 |
| [4/6] 風格 API 沒回應 | 8188 或 8100 被別的程式佔用，看上面「這台 DGX 已經有 ComfyUI」 |
| 沒有中文字幕 | 瀏覽器還在用舊畫面：關掉分頁重開 |
| 中文變成方框 | 沒有中文字型：`sudo apt install fonts-noto-cjk` |
| 手機掃 QR 出現 Error 1033 | 掃到的是舊通道的 QR（重開過），或通道斷了。重拍一張；還是不行就 `booth-start` 重開 |
| QR 網址是內網 IP，手機打不開 | 這個網路擋掉了 Cloudflare 通道。讓 DGX 改連手機熱點或 4G 分享器，再 `booth-start` |
| 找不到 USB 攝影機 | 插上後執行 `booth-reset` |
| 偵測不到人 | 臉正對鏡頭、光線打在臉上、距離 1～2 公尺 |
| remote 模式畫面延遲好幾秒 | 網路上傳太慢，調低 `laptop_cam.py` 的畫質 |
| `remote port forwarding failed for listen port 14747` | DGX 上舊連線還沒關：DGX 執行 `sudo fuser -k 14747/tcp`，再重開 bat |
| docker 出現 permission denied | `sudo usermod -aG docker $USER`，登出再登入 |
| git push 被拒絕（fetch first） | GitHub 上有別的改動，先 `git pull --rebase` 再 `git push` |

### 授權

原始程式碼來自 NVIDIA，採 Apache 2.0 授權。生圖、語言、語音模型請依各自的開源授權使用。
