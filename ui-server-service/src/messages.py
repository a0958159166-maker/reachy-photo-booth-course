# SPDX-FileCopyrightText: Copyright (c) 2025 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, RootModel

COLOR = Literal[
    "TRANSPARENT",
    "GRAY",
    "WHITE",
    "BLUE",
    "INTENSE_BLUE",
    "GREEN",
    "INTENSE_GREEN",
    "RED",
    "INTENSE_RED",
]


class BoundingCircle(BaseModel):
    center_x: float
    center_y: float
    radius: float
    is_primary: bool


class Transcript(BaseModel):
    text: str
    author: Literal["Bot", "User"]
    id: str | None = None
    translation: str | None = None  # 中文字幕


class StaticAnimation(BaseModel):
    type: Literal["Static"] = "Static"
    color: COLOR
    in_transition: float


class FillCircleAnimation(BaseModel):
    type: Literal["FillCircle"] = "FillCircle"
    primary_color: COLOR
    secondary_color: COLOR
    in_transition: float
    duration: float


class AskHuman(BaseModel):
    type: Literal["AskHuman"] = "AskHuman"


class GreetUser(BaseModel):
    type: Literal["GreetUser"] = "GreetUser"


class LookAtHuman(BaseModel):
    type: Literal["LookAtHuman"] = "LookAtHuman"
    captured_image: HttpUrl | None = None
    # 拍照亭改造：拍完就進等待畫面，進度從拍照那一刻開始算
    captured_at: float | None = None
    expected_seconds: float | None = None


class GenerateImage(BaseModel):
    type: Literal["GenerateImage"] = "GenerateImage"
    captured_image: HttpUrl
    generated_image: HttpUrl | None = None
    # 拍照亭改造：等待畫面用（選的風格、開始時間、預估要幾秒）
    style: str | None = None
    started_at: float | None = None
    expected_seconds: float | None = None


class RecentWork(BaseModel):
    """拍照亭改造：最近的作品，給待機輪播和操作面板的「最近作品」用"""

    image: HttpUrl
    qr_code: HttpUrl | None = None
    created_at: float


class AppState(BaseModel):
    message_type: Literal["AppState"] = "AppState"
    transcript: Transcript | None = None
    animation: StaticAnimation | FillCircleAnimation | None = Field(
        discriminator="type", default=None
    )
    tool: AskHuman | LookAtHuman | GenerateImage | GreetUser | None = Field(
        discriminator="type", default=None
    )
    tracking_data: list[BoundingCircle]
    qr_code: HttpUrl | None = None
    countdown_started_at: float | None = None
    countdown_duration: float | None = None
    recent_works: list[RecentWork] = Field(default_factory=list)


class Signalling(BaseModel):
    message_type: Literal["Signalling"] = "Signalling"
    type: Literal["offer", "answer"]
    sdp: str


class AbortMessage(BaseModel):
    message_type: Literal["AbortMessage"] = "AbortMessage"


class BaseMessage(RootModel):
    root: AppState | Signalling | AbortMessage = Field(discriminator="message_type")
