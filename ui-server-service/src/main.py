# SPDX-FileCopyrightText: Copyright (c) 2025 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import asyncio
import json
import os
import re
import signal
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from math import sqrt
from urllib.parse import urlparse

import httpx
import uvicorn
from configuration import UiServerConfig
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from messages import (
    AppState,
    AskHuman,
    BoundingCircle,
    FillCircleAnimation,
    GenerateImage,
    RecentWork,
    LookAtHuman,
    StaticAnimation,
    Transcript,
)
from pydantic import HttpUrl
from session import Session
from workmesh.config import load_config
from workmesh.messages import (
    Color,
    Command,
    Frame,
    Keypoint,
    LightCommand,
    PresenceStatus,
    RemoteControlCommand,
    UserDetection,
    UserUtteranceStatus,
)
from workmesh.messages import (
    Service as ServiceEnum,
)
from workmesh.service import Service
from workmesh.service_executor import ServiceExecutor

from workmesh import (
    ClipStatus,
    HumanSpeechRequest,
    ServiceCommand,
    ToolStatus,
    UserState,
    UserUtterance,
    camera_frame_topic,
    clip_status_topic,
    human_speech_request_topic,
    light_command_topic,
    remote_control_command_topic,
    routed_user_utterance_topic,
    service_command_topic,
    subscribe,
    tool_status_topic,
    user_detection_topic,
    user_state_topic,
)


TRANSLATE_PROMPT = """You are the live subtitle translator for an AI photo booth demo in Taiwan.
Translate each English line into natural, fluent Traditional Chinese as used in Taiwan (台灣用語),
the way a professional subtitle translator would: convey the meaning and the friendly, lively tone,
not word-for-word. Keep it short and easy to read at a glance.

Rules:
- Keep "Reachy" and "NVIDIA" in English.
- "booth" = 攤位, "photo booth" = 拍照亭, "QR code" stays "QR code".
- Use these exact names for art styles: anime=日系動漫, watercolor=水彩畫, oil painting=油畫,
  pencil sketch=鉛筆素描, 3D cartoon=3D 卡通, pixel art=像素藝術, cyberpunk=賽博龐克,
  Chinese ink painting=中國水墨, ukiyo-e=浮世繪, pop art=普普藝術, American comic=美式漫畫,
  claymation=黏土動畫, vintage film=復古底片, low poly=低多邊形, stained glass=彩繪玻璃.
- Do not add, drop or explain anything. No emojis, no quotes, no notes.
- Reply with the translation only, on one line."""

# 幾個示範，讓模型抓到語氣和用詞
TRANSLATE_EXAMPLES = [
    (
        "Hey there! Welcome to the NVIDIA booth. I'm Reachy! Want to make a cool photo together?",
        "嗨！歡迎來到 NVIDIA 攤位，我是 Reachy！要不要一起拍張超酷的照片？",
    ),
    (
        "Awesome choice! Hold still, I'm turning you into an anime hero in a neon city.",
        "選得好！先別動，我要把你變成霓虹城市裡的日系動漫英雄。",
    ),
    (
        "I'd like the watercolor style, with a starry sky.",
        "我想要水彩畫風格，背景加上星空。",
    ),
]


RECENT_WORKS_FILE = os.path.join(
    os.environ.get("BOOTH_DATA_DIR", "/data"), "recent_works.json"
)


class Translator:
    """拍照亭改造：把英文字幕翻成中文，用拍照亭自己的 gpt-oss-20b，不需要網路。"""

    def __init__(self, config: UiServerConfig):
        self.enabled = config.subtitle_translation
        self.url = config.translate_url
        self.model = config.translate_model
        self.timeout = config.translate_timeout
        self.cache: dict[str, str] = {}

    async def translate(self, text: str) -> str | None:
        text = text.strip()
        if not self.enabled or not text:
            return None
        if text in self.cache:
            return self.cache[text]
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": TRANSLATE_PROMPT},
                *[
                    m
                    for en, zh in TRANSLATE_EXAMPLES
                    for m in (
                        {"role": "user", "content": en},
                        {"role": "assistant", "content": zh},
                    )
                ],
                {"role": "user", "content": text},
            ],
            "temperature": 0.3,
            "max_tokens": 400,
            # 拍照亭改造：medium 太慢（字幕常常來不及），用 low＋詞彙表＋示範句
            "reasoning_effort": "low",
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(self.url, json=payload)
                response.raise_for_status()
                result = response.json()["choices"][0]["message"].get("content") or ""
        except Exception as e:  # 翻譯失敗就只顯示英文，不影響拍照流程
            print(f"[subtitle] translation failed: {e!r}")
            return None
        result = result.strip().strip('"「」')
        if not result:
            return None
        if len(self.cache) > 500:
            self.cache.clear()
        self.cache[text] = result
        return result


class State:
    def __init__(self, minio_host: str, translator: Translator | None = None):
        self.translator = translator
        self.state = AppState(tracking_data=[])
        self.user_state: PresenceStatus | None = None
        self.tracker_enabled: bool = True
        self.minio_host = minio_host
        # 拍照亭改造：最近作品存到檔案，重開也不會不見
        self.state.recent_works = self.load_recent_works()
        self.qr_code_task: asyncio.Task[None] | None = None
        self.transcript_task: asyncio.Task[None] | None = None
        self.translate_tasks: set[asyncio.Task[None]] = set()
        # 拍照亭改造：記最近幾次生圖花了幾秒，用來估計進度條
        self.generation_seconds: list[float] = []
        self.captured_at: float | None = None

    def load_recent_works(self) -> list[RecentWork]:
        try:
            with open(RECENT_WORKS_FILE, encoding="utf-8") as f:
                items = json.load(f)
        except FileNotFoundError:
            return []
        except Exception as e:
            print(f"[recent-works] 讀取失敗：{e!r}")
            return []
        works = []
        for item in items[:12]:
            try:
                # 換了網路 IP 會變，網址改成這次的位址
                image = urlparse(item["image"])._replace(netloc=self.minio_host).geturl()
                # 重開後 Cloudflare 網址會換，舊 QR 指向已關掉的通道，掃了會 Error 1033，直接不顯示
                qr = None
                works.append(
                    RecentWork(image=image, qr_code=qr, created_at=item["created_at"])
                )
            except Exception:
                continue
        print(f"[recent-works] 載入 {len(works)} 張作品")
        return works

    def save_recent_works(self):
        try:
            os.makedirs(os.path.dirname(RECENT_WORKS_FILE), exist_ok=True)
            tmp = RECENT_WORKS_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(
                    [w.model_dump(mode="json") for w in self.state.recent_works],
                    f,
                    ensure_ascii=False,
                )
            os.replace(tmp, RECENT_WORKS_FILE)
        except Exception as e:
            print(f"[recent-works] 存檔失敗：{e!r}")

    def expected_generation_seconds(self) -> float:
        recent = self.generation_seconds[-5:]
        # 從拍照到出圖（含 Reachy 思考的時間），第一次沒有紀錄先估 60 秒
        return sum(recent) / len(recent) if recent else 60.0

    def start_translation(
        self,
        transcript: Transcript,
        update_callback: Callable[[AppState], Awaitable[None]],
    ):
        """背景翻譯，翻好時如果字幕還是同一句，就補上中文。"""
        if self.translator is None or not self.translator.enabled:
            return

        async def run():
            translation = await self.translator.translate(transcript.text)
            if not translation:
                return
            if self.state.transcript is not transcript:
                print(f"[subtitle] skipped (subtitle already changed): {translation}")
                return
            transcript.translation = translation
            print(f"[subtitle] {transcript.text[:60]!r} -> {translation}")
            await update_callback(self.state)

        task = asyncio.create_task(run())
        self.translate_tasks.add(task)
        task.add_done_callback(self.translate_tasks.discard)

    async def update(
        self,
        utterance: UserUtterance,
        update_callback: Callable[[AppState], Awaitable[None]],
    ):
        # Cancel any pending clear task since we have new speech
        if self.transcript_task:
            self.transcript_task.cancel()
            self.transcript_task = None

        match utterance.status:
            case UserUtteranceStatus.USER_UTTERANCE_UPDATED:
                self.state.transcript = Transcript(text=utterance.text, author="User")
                return self.state
            case UserUtteranceStatus.USER_UTTERANCE_FINISHED:
                self.state.transcript = Transcript(text=utterance.text, author="User")
                self.start_translation(self.state.transcript, update_callback)

                # Wait a few seconds before clearing the transcript
                # (拍照亭改造：3 秒改 5 秒，留時間給中文字幕)
                duration = 5.0

                async def clear_task():
                    await asyncio.sleep(duration)
                    self.state.transcript = None
                    await update_callback(self.state)

                self.transcript_task = asyncio.create_task(clear_task())
                return self.state
        return None

    async def update_bot_speech(
        self,
        request: HumanSpeechRequest,
        update_callback: Callable[[AppState], Awaitable[None]],
    ):
        # Cancel any pending clear task
        if self.transcript_task:
            self.transcript_task.cancel()
            self.transcript_task = None

        self.state.transcript = Transcript(
            text=request.script, author="Bot", id=request.action_uuid
        )
        self.start_translation(self.state.transcript, update_callback)
        return self.state

    async def update_clip_status(
        self,
        clip_status: ClipStatus,
        update_callback: Callable[[AppState], Awaitable[None]],
    ):
        if (
            clip_status.status == ClipStatus.Status.FINISHED
            and self.state.transcript
            and self.state.transcript.id == clip_status.action_uuid
        ):
            # Wait 3 seconds before clearing the transcript
            duration = 3.0

            async def clear_task():
                await asyncio.sleep(duration)
                self.state.transcript = None
                await update_callback(self.state)

            self.transcript_task = asyncio.create_task(clear_task())
            return self.state
        return None

    def distance(self, a: Keypoint, b: Keypoint):
        return sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2)

    async def update_service(self, command: ServiceCommand):
        match command.target_service:
            case ServiceEnum.AGENT:
                if command.command == Command.RESTART:
                    self.state = AppState(
                        tracking_data=[], recent_works=self.state.recent_works
                    )
                    print("Restarting, going to sleep...")
                    return self.state
            case ServiceEnum.TRACKER:
                self.state.tracking_data = []
                self.tracker_enabled = command.command == Command.ENABLE
                return self.state

    async def update_detection(self, detection: UserDetection):
        if not self.tracker_enabled:
            return None
        tracking_data = []
        for i, skel in enumerate(detection.skeletons):
            nose = skel.keypoints[0]
            left_ear = skel.keypoints[3]
            right_ear = skel.keypoints[4]
            gravity_center_x = (left_ear.x + right_ear.x + nose.x) / 3
            gravity_center_y = (left_ear.y + right_ear.y + nose.y) / 3
            gravity_center = Keypoint(
                x=gravity_center_x, y=gravity_center_y, confidence=1
            )
            radius = max(
                self.distance(nose, gravity_center),
                self.distance(left_ear, gravity_center),
                self.distance(right_ear, gravity_center),
            )

            is_primary = i == detection.marker_id
            if self.state == PresenceStatus.USER_DISAPPEARED:
                is_primary = False
            tracking_data.append(
                BoundingCircle(
                    center_x=gravity_center_x,
                    center_y=gravity_center_y,
                    radius=radius,
                    is_primary=is_primary,
                )
            )
        self.state.tracking_data = tracking_data
        return self.state

    async def update_tool(
        self, tool: ToolStatus, update_callback: Callable[[AppState], Awaitable[None]]
    ):
        match tool.status:
            case ToolStatus.Status.TOOL_CALL_STARTED:
                match tool.name:
                    case "ask_human":
                        if isinstance(self.state.tool, GenerateImage):
                            return None
                        self.state.tool = AskHuman()
                        return self.state
                    case "look_at_human":
                        self.state.tool = LookAtHuman()
                        return self.state
                    case "generate_image":
                        value = tool.input.get("image_url_or_path")
                        assert value is not None
                        url = urlparse(value.string_value)
                        new_url = url._replace(netloc=self.minio_host).geturl()
                        style = tool.input.get("style")
                        # 進度從拍照那一刻開始算（拍完就已經進等待畫面了）
                        started_at = time.time()
                        if self.captured_at and started_at - self.captured_at < 180:
                            started_at = self.captured_at
                        self.captured_at = None
                        self.state.tool = GenerateImage(
                            captured_image=HttpUrl(new_url),
                            style=style.string_value if style is not None else None,
                            started_at=started_at,
                            expected_seconds=self.expected_generation_seconds(),
                        )
                        return self.state
            case ToolStatus.Status.TOOL_CALL_PROCESSED:
                match tool.name:
                    case "ask_human":
                        if isinstance(self.state.tool, GenerateImage):
                            self.state.tool = AskHuman()
                            return self.state
            case ToolStatus.Status.TOOL_CALL_COMPLETED:
                match tool.name:
                    case "generate_image":
                        print(tool.response)
                        # Expected response format:
                        # GenerateImageOutput(image_url='...', qrcode_url='...')
                        # We use regex to extract the URLs
                        image_url_match = re.search(r"image_url='(.*?)'", tool.response)
                        qrcode_url_match = re.search(
                            r"qrcode_url='(.*?)'", tool.response
                        )

                        if image_url_match:
                            url = urlparse(image_url_match.group(1))
                            new_url = url._replace(netloc=self.minio_host).geturl()
                            assert isinstance(self.state.tool, GenerateImage)
                            previous = self.state.tool
                            if previous.started_at:
                                self.generation_seconds.append(
                                    time.time() - previous.started_at
                                )
                            self.state.tool = GenerateImage(
                                captured_image=previous.captured_image,
                                generated_image=HttpUrl(new_url),
                                style=previous.style,
                            )


                        if qrcode_url_match:
                            url = urlparse(qrcode_url_match.group(1))
                            new_url = url._replace(netloc=self.minio_host).geturl()
                            self.state.qr_code = HttpUrl(new_url)

                        # 拍照亭改造：記到「最近作品」（最多 12 張，只存在記憶體，重開就清空）
                        if image_url_match and isinstance(self.state.tool, GenerateImage):
                            work = RecentWork(
                                image=self.state.tool.generated_image,
                                qr_code=self.state.qr_code if qrcode_url_match else None,
                                created_at=time.time(),
                            )
                            self.state.recent_works = [work, *self.state.recent_works][:12]
                            self.save_recent_works()

                        if qrcode_url_match:
                            await update_callback(self.state)
                        return self.state
                    case "look_at_human":
                        url = urlparse(tool.response.split("=")[1][1:-1])
                        new_url = url._replace(netloc=self.minio_host).geturl()
                        self.captured_at = time.time()
                        self.state.tool = LookAtHuman(
                            captured_image=HttpUrl(new_url),
                            captured_at=self.captured_at,
                            expected_seconds=self.expected_generation_seconds(),
                        )
                        return self.state
        return None

    async def update_user_state(self, user_state: UserState):
        self.user_state = user_state.status
        if user_state.status == PresenceStatus.USER_DISAPPEARED:
            for circle in self.state.tracking_data:
                circle.is_primary = False
            return self.state
        return None

    async def update_light(self, command: LightCommand):
        if command.HasField("static_animation"):
            static = command.static_animation
            self.state.animation = StaticAnimation(
                color=Color.Name(static.color),  # type: ignore[arg-type]
                in_transition=static.in_transition_duration,
            )
            if static.color == Color.GRAY:
                self.state.countdown_started_at = time.time()
                self.state.countdown_duration = static.in_transition_duration
                print(f"[countdown] 開始倒數 {static.in_transition_duration} 秒")
            else:
                self.state.countdown_started_at = None
                self.state.countdown_duration = None
        elif command.HasField("fill_circle_animation"):
            self.state.countdown_started_at = None
            self.state.countdown_duration = None
            fill = command.fill_circle_animation
            self.state.animation = FillCircleAnimation(
                primary_color=Color.Name(fill.primary_color),  # type: ignore[arg-type]
                secondary_color=Color.Name(fill.secondary_color),  # type: ignore[arg-type]
                in_transition=fill.in_transition_duration,
                duration=fill.fill_duration,
            )
        return self.state

    def handle_abort(self):
        self.state = AppState(tracking_data=[], recent_works=self.state.recent_works)
        return self.state


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config(UiServerConfig)
    app.state.app_state = State(config.minio_public_host, Translator(config))
    app.state.sessions = []

    service = UiServerService(config)
    app.state.service = service
    executor = ServiceExecutor([service])

    async def run():
        try:
            await executor.run(handle_sigint=False)
        except Exception:
            os.kill(os.getpid(), signal.SIGINT)

    task = asyncio.create_task(run())
    yield
    await executor.cleanup_async()
    await task


app = FastAPI(lifespan=lifespan)
# 拍照亭改造：操作面板（8888）要讀「最近作品」，允許跨來源讀取
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"])


@app.get("/api/recent")
async def recent_works():
    return [w.model_dump(mode="json") for w in app.state.app_state.state.recent_works]


@app.websocket("/ws")
async def connect(websocket: WebSocket):
    async with Session(websocket, on_abort=app.state.service.send_abort) as session:
        app.state.sessions.append(session)
        await session.update(app.state.app_state.state)
        await session.run()
        app.state.sessions.remove(session)


class UiServerService(Service):
    def __init__(self, config: UiServerConfig | None = None) -> None:
        super().__init__(config)

    async def send_abort(self):
        await self.publish(
            remote_control_command_topic, RemoteControlCommand(command="abort")
        )

    @subscribe(remote_control_command_topic)
    async def remote_control_command(self, command: RemoteControlCommand):
        if (
            command.command.lower() == "abort"
            and (state := app.state.app_state.handle_abort()) is not None
        ):
            for s in app.state.sessions:
                await s.update(state)

    @subscribe(routed_user_utterance_topic)
    async def user_utterance(self, utterance: UserUtterance):
        async def update_callback(state):
            for s in app.state.sessions:
                await s.update(state)

        if (
            state := await app.state.app_state.update(utterance, update_callback)
        ) is not None:
            for s in app.state.sessions:
                await s.update(state)

    @subscribe(human_speech_request_topic)
    async def human_speech_request(self, request: HumanSpeechRequest):
        async def update_callback(state):
            for s in app.state.sessions:
                await s.update(state)

        if (
            state := await app.state.app_state.update_bot_speech(
                request, update_callback
            )
        ) is not None:
            for s in app.state.sessions:
                await s.update(state)

    @subscribe(clip_status_topic)
    async def clip_status(self, clip_status: ClipStatus):
        async def update_callback(state):
            for s in app.state.sessions:
                await s.update(state)

        if (
            state := await app.state.app_state.update_clip_status(
                clip_status, update_callback
            )
        ) is not None:
            for s in app.state.sessions:
                await s.update(state)

    @subscribe(camera_frame_topic)
    async def camera_frame(self, frame: Frame):
        for s in app.state.sessions:
            await s.update_frame(frame)

    @subscribe(tool_status_topic)
    async def tool_status(self, tool: ToolStatus):
        async def update_callback(state):
            for s in app.state.sessions:
                await s.update(state)

        if (
            state := await app.state.app_state.update_tool(tool, update_callback)
        ) is not None:
            for s in app.state.sessions:
                await s.update(state)

    @subscribe(user_detection_topic)
    async def tracker_data(self, user_detection: UserDetection):
        if (
            state := await app.state.app_state.update_detection(user_detection)
        ) is not None:
            for s in app.state.sessions:
                await s.update(state)

    @subscribe(service_command_topic)
    async def service_command(self, service_command: ServiceCommand):
        if (
            state := await app.state.app_state.update_service(service_command)
        ) is not None:
            for s in app.state.sessions:
                await s.update(state)

    @subscribe(user_state_topic)
    async def user_state(self, user_state: UserState):
        if (
            state := await app.state.app_state.update_user_state(user_state)
        ) is not None:
            for s in app.state.sessions:
                await s.update(state)

    @subscribe(light_command_topic)
    async def light_command(self, command: LightCommand):
        if (state := await app.state.app_state.update_light(command)) is not None:
            for s in app.state.sessions:
                await s.update(state)


if __name__ == "__main__":
    config = load_config(UiServerConfig)
    uvicorn.run(
        "main:app",
        port=config.port,
        host=str(config.host),
        log_level=config.log_level.lower(),
        workers=1,
        reload=False,
    )
