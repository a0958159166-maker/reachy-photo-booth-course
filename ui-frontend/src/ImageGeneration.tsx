/**
 * Copyright 2025 NVIDIA Corporation
 * SPDX-License-Identifier: Apache-2.0
 *
 * 拍照亭改造：
 * 1. 拍完照先秀幾秒彩色原圖（拍立得樣式）
 * 2. 接著是原版的像素動畫等待畫面，中間加上「你知道嗎？」小卡
 * 時間一律用這台瀏覽器自己的時鐘計算，不受 DGX 時鐘影響。
 */

import classnames from "classnames";
import { useEffect, useMemo, useState } from "react";
import { usePixelatedImage } from "./hooks/usePixelatedImage";
import { shuffleArray } from "./utils/shuffle";
import { GENERAL_FACTS, getStyleInfo } from "./styleFacts";

interface ImageGenerationProps {
  capturedImageUrl: string;
  generatedImageUrl: string | null;
  className?: string;
  styleId?: string | null;
  // 下面兩個保留給 App 傳入，這一版沒有用到
  startedAt?: number | null;
  expectedSeconds?: number | null;
}

const ZH_FONT =
  "'Noto Sans CJK TC', 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', sans-serif";
const ACCENT = "#76b900";
const REVEAL_SECONDS = 4; // 彩色原圖停留秒數
const FACT_SECONDS = 7; // 每張小卡停留秒數

export default function ImageGeneration({
  capturedImageUrl,
  generatedImageUrl,
  className,
  styleId = null
}: ImageGenerationProps) {
  const canvasRef = usePixelatedImage(capturedImageUrl);

  // 第一次看到這張照片的時間（用本機時鐘）
  const [shownAt, setShownAt] = useState(() => Date.now());
  useEffect(() => setShownAt(Date.now()), [capturedImageUrl]);
  const [revealing, setRevealing] = useState(true);
  useEffect(() => {
    setRevealing(true);
    const left = Math.max(0, REVEAL_SECONDS * 1000 - (Date.now() - shownAt));
    const timer = setTimeout(() => setRevealing(false), left);
    return () => clearTimeout(timer);
  }, [shownAt]);

  const styleInfo = getStyleInfo(styleId);
  const facts = useMemo(
    () => [...shuffleArray(styleInfo?.facts ?? []), ...shuffleArray(GENERAL_FACTS)],
    [styleInfo]
  );
  const [factIndex, setFactIndex] = useState(0);
  useEffect(() => setFactIndex(0), [facts]);
  useEffect(() => {
    const timer = setInterval(() => setFactIndex((i) => i + 1), FACT_SECONDS * 1000);
    return () => clearInterval(timer);
  }, []);

  if (generatedImageUrl) {
    return (
      <div className={classnames("relative", className)}>
        <img src={generatedImageUrl} className={classnames("object-cover", className)} />
      </div>
    );
  }

  // 1. 剛拍完：彩色原圖
  if (revealing) {
    return (
      <div
        className={classnames("relative overflow-hidden flex flex-col items-center justify-center", className)}
        style={{ fontFamily: ZH_FONT, background: "radial-gradient(circle at 50% 40%, #1f2a12 0%, #0a0a0a 70%)" }}
      >
        <div
          className="bg-white p-[1.6vh] pb-[6vh] rounded-[0.6vh]"
          style={{
            transform: "rotate(-2deg)",
            boxShadow: "0 3vh 8vh rgba(0,0,0,0.7)",
            animation: "boothPop 0.5s cubic-bezier(.2,1.4,.4,1) both"
          }}
        >
          <img src={capturedImageUrl} className="h-[68vh] w-auto max-w-[80vw] object-cover block" />
          <div className="text-center text-[3.6vh] font-bold text-[#222] mt-[1.6vh]">拍好囉！📸</div>
        </div>
        <div className="absolute inset-0 bg-white pointer-events-none" style={{ animation: "boothFlash 0.6s ease-out both" }} />
        <style>{`
          @keyframes boothFlash { from { opacity: 0.9; } to { opacity: 0; } }
          @keyframes boothPop { from { opacity: 0; transform: rotate(-2deg) scale(0.85); } to { opacity: 1; transform: rotate(-2deg) scale(1); } }
        `}</style>
      </div>
    );
  }

  // 2. 等待：原版像素動畫＋小知識卡
  const fact = facts.length ? facts[factIndex % facts.length] : null;
  return (
    <div className={classnames("relative", className)} style={{ fontFamily: ZH_FONT }}>
      <canvas
        ref={canvasRef}
        className={classnames("object-cover opacity-30 [image-rendering:pixelated]", className)}
      />
      <div className="absolute inset-0 flex flex-col items-center justify-center text-white px-[6vh] [text-shadow:0_2px_8px_rgba(0,0,0,0.8)]">
        <div className="text-[2.4vh] tracking-[0.3em] mb-[1.2vh]" style={{ color: ACCENT }}>
          AI 創作中
        </div>
        <div className="text-[7vh] font-bold leading-tight text-center">
          {styleInfo ? `正在把你變成「${styleInfo.name}」…` : "正在幫你創作專屬作品…"}
        </div>

        {fact && (
          <div
            key={fact}
            className="mt-[5vh] max-w-[62vw] rounded-[2.2vh] px-[3.6vh] py-[2.8vh] [text-shadow:none]"
            style={{
              background: "rgba(10, 12, 18, 0.72)",
              border: "1px solid rgba(255,255,255,0.12)",
              boxShadow: "0 1.5vh 4vh rgba(0,0,0,0.45)",
              animation: "boothCardIn 0.6s ease both"
            }}
          >
            <div className="text-[2.2vh] font-bold mb-[1.2vh]" style={{ color: ACCENT }}>
              💡 你知道嗎？
            </div>
            <div className="text-[3.4vh] leading-[1.5em]">{fact}</div>
          </div>
        )}
      </div>
      <style>{`
        @keyframes boothCardIn { from { opacity: 0; transform: translateY(1.2vh); } to { opacity: 1; transform: none; } }
      `}</style>
    </div>
  );
}
