/**
 * Copyright 2025 NVIDIA Corporation
 * SPDX-License-Identifier: Apache-2.0
 */

type COLOR =
  | "TRANSPARENT"
  | "GRAY"
  | "WHITE"
  | "BLUE"
  | "INTENSE_BLUE"
  | "GREEN"
  | "INTENSE_GREEN"
  | "RED"
  | "INTENSE_RED";

type BoundingCircle = {
  center_x: number;
  center_y: number;
  radius: number;
  is_primary: boolean;
};

export type Transcript = {
  text: string;
  author: "Bot" | "User";
  translation?: string | null;
};

type StaticAnimation = {
  type: "Static";
  color: COLOR;
  in_transition: number;
};

type FillCircleAnimation = {
  type: "FillCircle";
  primary_color: COLOR;
  secondary_color: COLOR;
  in_transition: number;
  duration: number;
};

type AskHuman = {
  type: "AskHuman";
};

type GreetUser = {
  type: "GreetUser";
};

type LookAtHuman = {
  type: "LookAtHuman";
  captured_image: string | null;
  captured_at?: number | null;
  expected_seconds?: number | null;
};

type GenerateImage = {
  type: "GenerateImage";
  captured_image: string;
  generated_image: string | null;
  style?: string | null;
  started_at?: number | null;
  expected_seconds?: number | null;
};


type Tool = AskHuman | LookAtHuman | GenerateImage | GreetUser;
type Animation = StaticAnimation | FillCircleAnimation;

// 拍照亭改造：最近作品（待機輪播用）
export type RecentWork = {
  image: string;
  qr_code: string | null;
  created_at: number;
};

export type AppState = {
  message_type: "AppState";
  transcript: Transcript | null;
  animation: Animation | null;
  tool: Tool | null;
  tracking_data: BoundingCircle[];
  qr_code: string | null;
  countdown_started_at: number | null;
  countdown_duration: number | null;
  recent_works?: RecentWork[];
};

export type Signalling = {
  message_type: "Signalling";
  type: "offer" | "answer";
  sdp: string;
};

export type AbortMessage = {
  message_type: "AbortMessage";
};

export type BaseMessage = AppState | Signalling | AbortMessage;
