/**
 * Copyright 2025 NVIDIA Corporation
 * SPDX-License-Identifier: Apache-2.0
 *
 * 拍照亭改造：電影字幕風格。
 * - 沒有底框，只有白字加陰影，不擋畫面
 * - 中文翻好就只顯示中文；還在翻（或翻譯失敗）時才顯示英文小字
 * - 句子長就自動縮小字，整句都看得到
 */

import classnames from "classnames";
import { useEffect, useState } from "react";
import type { Transcript } from "./types/api";

interface TranscriptProps {
  className?: string;
  transcript: Transcript | null;
}

const SPEAKERS = {
  Bot: { label: "Reachy", color: "#8CC8FF" },
  User: { label: "你", color: "#8CFF8C" }
};

const ZH_FONT =
  "'Noto Sans CJK TC', 'Noto Sans TC', 'Noto Sans CJK SC', 'PingFang TC', 'Microsoft JhengHei', sans-serif";

// 電影字幕常用的描邊陰影：任何背景上都看得清楚，又不用底框
const SUBTITLE_SHADOW =
  "0 0 0.4vh rgba(0,0,0,0.95), 0 0 0.9vh rgba(0,0,0,0.85), 0 0.3vh 1.4vh rgba(0,0,0,0.7)";

const WORDS_PER_SECOND = 2.3;

function getScrollDuration(text: string | undefined) {
  if (!text) return 0;
  const wordCount = text.trim().split(/\s+/).length;
  return wordCount / WORDS_PER_SECOND;
}

function getChineseFontSize(text: string) {
  const n = text.length;
  if (n <= 28) return "3.6vh";
  if (n <= 56) return "3.1vh";
  return "2.6vh";
}

export default function Transcript({ className, transcript }: TranscriptProps) {
  const [displayedTranscript, setDisplayedTranscript] =
    useState<Transcript | null>(null);
  const [translationVisible, setTranslationVisible] = useState(false);

  useEffect(() => {
    if (transcript) {
      setDisplayedTranscript(transcript);
    } else {
      const timer = setTimeout(() => setDisplayedTranscript(null), 1000);
      return () => clearTimeout(timer);
    }
  }, [transcript]);

  const translation = displayedTranscript?.translation;

  useEffect(() => {
    setTranslationVisible(false);
    if (!translation) return;
    const frame = requestAnimationFrame(() => setTranslationVisible(true));
    return () => cancelAnimationFrame(frame);
  }, [translation]);

  const scrollDuration = getScrollDuration(displayedTranscript?.text);
  const speaker = SPEAKERS[displayedTranscript?.author ?? "User"];

  return (
    <div
      className={classnames(
        "flex flex-col items-center text-center transition-opacity",
        transcript ? "opacity-100 duration-200" : "opacity-0 duration-700",
        className
      )}
      style={{ textShadow: SUBTITLE_SHADOW }}
    >
      {displayedTranscript && (
        <>
          {/* 說話者：小小一行，用顏色區分 */}
          <div
            className="text-[1.8vh] font-bold tracking-wider mb-[0.4vh]"
            style={{ color: speaker.color, fontFamily: ZH_FONT }}
          >
            {speaker.label}
          </div>

          {translation ? (
            <div
              className={classnames(
                "max-w-full font-bold text-white leading-[1.35em] transition-all duration-300",
                translationVisible
                  ? "opacity-100 translate-y-0"
                  : "opacity-0 translate-y-[0.5vh]"
              )}
              style={{
                fontSize: getChineseFontSize(translation),
                fontFamily: ZH_FONT,
                letterSpacing: "0.04em"
              }}
            >
              {translation}
            </div>
          ) : (
            // 中文還沒到（或翻譯失敗）：先顯示英文，長句會慢慢往上捲
            <div
              className={classnames(
                "max-w-full overflow-hidden text-[2.6vh] h-[3.6em] leading-[1.2em] font-semibold text-white/90",
                "mask-[linear-gradient(to_bottom,transparent_0%,black_8%,black_92%,transparent_100%)]"
              )}
            >
              <div
                key={displayedTranscript.text}
                className={classnames({
                  "animate-scroll-transcript": scrollDuration > 0
                })}
                style={{ animationDuration: `${scrollDuration}s` }}
              >
                {displayedTranscript.text}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
