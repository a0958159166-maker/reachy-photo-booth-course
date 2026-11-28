# 作業 4：UML 類別圖、循序圖與活動圖

> Reachy AI 變身攝影棚｜[回到專案首頁](README.md)｜使用案例見 [hw3.md](hw3.md)

## 1. 類別圖（Class Diagram）

大部分類別名稱與屬性取自系統實際的程式碼（互動狀態機、UI 伺服器、生圖工具），只列出與主要功能有關的部分；`PhotoBoothAgent` 和 `StyleAPI` 是把整個服務簡化成一個類別來表示。

```mermaid
classDiagram
    direction LR

    class PhotoBoothBotStateMachine {
        -state: 待機/喚醒/找人/追蹤/思考/拍照
        +start()
        +wake_up()
        +find_user()
        +track_user()
        +think()
        +take_picture()
        +abort()
    }

    class PhotoBoothAgent {
        -llm: 語言模型
        +handle_utterance(text)
        +call_tool(name, input)
    }

    class GenerateImageTool {
        -style_api_url: str
        -style_api_key: str
        -qrcode_expires: 12 小時
        +generate(input: GenerateImageInput) GenerateImageOutput
    }

    class GenerateImageInput {
        +image_url_or_path: str
        +style: str
        +prompt: str
    }

    class GenerateImageOutput {
        +image_url: str
        +qrcode_url: str
        +description: str
    }

    class StyleAPI {
        +styles: 15 種畫風
        +convert(image, style) image
    }

    class SplitMinio {
        -uploader: 內部 MinIO
        -signer: 公開網址 MinIO
        +put_object(bucket, key, data)
        +presigned_get_object(bucket, key, expires) url
    }

    class UiServerState {
        -transcript: Transcript
        -tool: LookAtHuman / GenerateImage
        -countdown_started_at: float
        -countdown_duration: float
        -recent_works: list~RecentWork~
        +update_tool(tool)
        +update_light(command)
        +save_recent_works()
    }

    class Translator {
        -model: 語言模型
        +translate(text) str
    }

    class Transcript {
        +text: str
        +author: Bot / User
        +translation: str
    }

    class LookAtHuman {
        +captured_image: url
        +captured_at: float
    }

    class GenerateImage {
        +captured_image: url
        +generated_image: url
        +style: str
        +started_at: float
    }

    class RecentWork {
        +image: url
        +qr_code: url
        +created_at: float
    }

    PhotoBoothBotStateMachine --> PhotoBoothAgent : 轉交使用者發言
    PhotoBoothAgent --> GenerateImageTool : 呼叫工具
    GenerateImageTool ..> GenerateImageInput : 接收
    GenerateImageTool ..> GenerateImageOutput : 回傳
    GenerateImageTool --> StyleAPI : 送出照片與畫風
    GenerateImageTool --> SplitMinio : 上傳作品、簽發下載連結
    UiServerState --> Translator : 翻譯字幕
    UiServerState *-- "0..1" Transcript
    UiServerState o-- "0..1" LookAtHuman
    UiServerState o-- "0..1" GenerateImage
    UiServerState *-- "0..12" RecentWork
```

| 類別 | 所在服務 | 職責 |
|---|---|---|
| PhotoBoothBotStateMachine | 互動管理服務 | 控制整個互動流程的狀態切換 |
| PhotoBoothAgent | Agent 服務 | 用語言模型理解使用者，決定要呼叫哪個工具 |
| GenerateImageTool | Agent 服務 | 呼叫風格 API 生圖，上傳作品並產生 QR code |
| StyleAPI | 風格 API（ComfyUI） | 把照片轉成指定畫風 |
| SplitMinio | Agent 服務 | 用內部連線上傳、用公開網址簽發下載連結 |
| UiServerState | UI 伺服器 | 保存螢幕畫面需要的所有狀態，推送給前端 |
| Translator | UI 伺服器 | 把 Reachy 的英文翻成中文字幕 |
| RecentWork | UI 伺服器 | 一筆最近作品，最多保留 12 筆 |

---

## 2. UC-1 對話並選擇畫風

### 循序圖

```mermaid
sequenceDiagram
    actor U as 體驗者
    participant P as 操作面板 / 麥克風
    participant ASR as 語音辨識
    participant SM as 互動狀態機
    participant AG as AI Agent
    participant TTS as 語音合成
    participant UI as 螢幕（UI 伺服器）

    U->>P: 說話或按「開始」
    P->>SM: 使用者發言事件
    SM->>SM: 待機 → 喚醒 → 找人追蹤
    SM->>AG: 轉交使用者發言
    AG->>TTS: 打招呼、詢問畫風
    TTS-->>U: Reachy 語音
    AG->>UI: 對話文字
    UI->>UI: 翻譯成中文字幕
    UI-->>U: 顯示中文字幕
    U->>P: 說出或點選畫風
    P->>ASR: 語音
    ASR->>AG: 文字
    AG->>AG: 語言模型判斷畫風
    alt 有明確畫風
        AG->>TTS: 確認畫風
        TTS-->>U: 「好，我們來拍照！」
    else 沒有明確畫風
        AG->>TTS: 推薦幾種畫風
        TTS-->>U: 請使用者再選一次
    end
```

### 活動圖

```mermaid
flowchart TD
    S((開始)) --> A["待機：輪播最近作品"]
    A --> B{"有人說話或按開始？"}
    B -- 否 --> A
    B -- 是 --> C["Reachy 醒來打招呼"]
    C --> D{"攝影機找到使用者？"}
    D -- 否，逾時 --> A
    D -- 是 --> E["追蹤使用者"]
    E --> F["Reachy 詢問想要的畫風<br/>並顯示中文字幕"]
    F --> G["使用者說出或點選畫風"]
    G --> H{"語言模型判斷：<br/>畫風明確？"}
    H -- 否 --> I["推薦幾種畫風"]
    I --> G
    H -- 是 --> J["確認畫風"]
    J --> K((進入 UC-2))
```

---

## 3. UC-2 倒數拍照並生成作品（核心功能）

### 循序圖

```mermaid
sequenceDiagram
    actor U as 體驗者
    participant AG as AI Agent
    participant SM as 互動狀態機
    participant CAM as 攝影機
    participant UI as 螢幕（UI 伺服器）
    participant API as 風格 API
    participant S3 as 圖片儲存（MinIO）

    AG->>SM: 開始拍照
    SM->>UI: 倒數燈號（約 7 秒）
    UI-->>U: 「準備拍照囉！」倒數
    SM->>CAM: 拍照
    CAM-->>AG: 照片
    AG->>UI: 拍好的照片
    UI-->>U: 彩色拍立得 4 秒
    AG->>API: 照片＋畫風
    UI-->>U: 像素動畫＋冷知識卡（每 7 秒換一張）
    alt 生成成功
        API-->>AG: 作品
        AG->>S3: 上傳作品與下載頁
        S3-->>AG: 下載連結（12 小時有效）
        AG->>AG: 把連結轉成 QR code
        AG->>UI: 作品＋QR code
        UI->>UI: 加入最近作品（最多 12 張）
        UI-->>U: 顯示作品與 QR code
    else 失敗或逾時
        API-->>AG: 錯誤
        AG-->>U: Reachy 說明狀況，詢問是否重拍
    end
```

### 活動圖

```mermaid
flowchart TD
    S((開始)) --> A["螢幕倒數「準備拍照囉！」"]
    A --> B["攝影機拍照"]
    B --> C["顯示彩色原圖 4 秒"]
    C --> D["送出照片與畫風到風格 API"]
    D --> E["顯示像素動畫與冷知識卡"]
    E --> F{"作品生成完成？"}
    F -- 還沒 --> G["每 7 秒換一張冷知識卡"]
    G --> F
    F -- 失敗或逾時 --> H["Reachy 說明狀況"]
    H --> I{"使用者要重拍？"}
    I -- 是 --> A
    I -- 否 --> Z((結束，回到待機))
    F -- 完成 --> J["上傳作品到圖片儲存"]
    J --> K["產生 12 小時有效的下載連結"]
    K --> L["產生 QR code"]
    L --> M["顯示作品與 QR code"]
    M --> N["加入最近作品"]
    N --> Y((進入 UC-3))
```

---

## 4. UC-3 掃碼下載作品

### 循序圖

```mermaid
sequenceDiagram
    actor U as 體驗者
    participant PH as 手機
    participant CF as 公開通道（Cloudflare）
    participant S3 as 圖片儲存（MinIO）

    U->>PH: 用相機掃 QR code
    PH->>CF: 開啟下載連結（4G 也可以）
    CF->>S3: 轉送請求
    S3->>S3: 檢查連結簽章與期限
    alt 連結有效
        S3-->>CF: 下載頁＋作品
        CF-->>PH: 顯示作品
        U->>PH: 長按儲存
    else 超過 12 小時已失效
        S3-->>PH: 連結已失效
        PH-->>U: 請重新拍照
    end
```

### 活動圖

```mermaid
flowchart TD
    S((開始)) --> A{"現場看得到 QR code？"}
    A -- 否，錯過了 --> B["到待機輪播找自己的作品"]
    B --> C["掃「錯過了？掃這裡下載」"]
    A -- 是 --> D["用手機掃 QR code"]
    C --> E
    D --> E{"手機連得到？"}
    E -- 公開通道：4G 或任何網路 --> F{"連結還在 12 小時內？"}
    E -- 內網模式：需連同一個網路 --> F
    F -- 否 --> G["顯示連結失效"]
    G --> Z((結束))
    F -- 是 --> H["開啟下載頁"]
    H --> I["儲存作品到手機"]
    I --> Z
```
