/**
 * Copyright 2025 NVIDIA Corporation
 * SPDX-License-Identifier: Apache-2.0
 *
 * 拍照亭改造：待機畫面。有最近作品時輪播作品（附 QR code，錯過的人可以補掃），
 * 沒有作品時維持原本的畫面。
 */

import classnames from "classnames";
import { useEffect, useState } from "react";
import FloatingImages from "./FloatingImages";
import mic from "./assets/mic.png";
import type { RecentWork } from "./types/api";

const ZH_FONT =
  "'Noto Sans CJK TC', 'Noto Sans TC', 'PingFang TC', 'Microsoft JhengHei', sans-serif";
const SLIDE_SECONDS = 5;

function timeAgo(createdAt: number) {
  const minutes = Math.max(0, Math.floor((Date.now() / 1000 - createdAt) / 60));
  if (minutes < 1) return "剛剛";
  if (minutes < 60) return `${minutes} 分鐘前`;
  return `${Math.floor(minutes / 60)} 小時前`;
}

export default function Sleeping({
  className,
  recentWorks = []
}: {
  className: string;
  recentWorks?: RecentWork[];
}) {
  const [index, setIndex] = useState(0);

  useEffect(() => {
    if (recentWorks.length < 2) return;
    const timer = setInterval(
      () => setIndex((i) => (i + 1) % recentWorks.length),
      SLIDE_SECONDS * 1000
    );
    return () => clearInterval(timer);
  }, [recentWorks.length]);

  // 有新作品進來時從最新那張開始
  const newest = recentWorks[0]?.created_at;
  useEffect(() => setIndex(0), [newest]);

  if (recentWorks.length === 0) {
    return (
      <div
        className={classnames(
          "flex flex-col items-center justify-center relative overflow-hidden",
          className
        )}
      >
        <FloatingImages className="absolute top-0 left-0 z-0" />
        <img src={mic} className="h-1/3 opacity-80 mb-[2vh]" />
        <p className="text-[4.5vh] text-center z-10 leading-[1em] mb-[2vh]">
          Wake up Reachy
          <br />
          with the mic
        </p>
      </div>
    );
  }

  const current = recentWorks[Math.min(index, recentWorks.length - 1)];

  return (
    <div
      className={classnames(
        "flex flex-col items-center justify-center relative overflow-hidden",
        className
      )}
      style={{ fontFamily: ZH_FONT }}
    >
      <FloatingImages className="absolute top-0 left-0 z-0 opacity-30" />

      <div className="z-10 text-[2.6vh] font-bold tracking-[0.2em] text-[#76b900] mb-[2vh]">
        最近作品
      </div>

      <div className="z-10 flex items-end gap-[3vh]">
        {/* 作品：交叉淡入淡出 */}
        <div className="relative h-[58vh] aspect-square">
          {recentWorks.map((work, i) => (
            <img
              key={work.created_at}
              src={work.image}
              className={classnames(
                "absolute inset-0 h-full w-full object-cover rounded-[2vh] transition-opacity duration-1000",
                i === index ? "opacity-100" : "opacity-0"
              )}
              style={{
                boxShadow:
                  "0 2vh 6vh rgba(0,0,0,0.6), 0 0 0 0.3vh rgba(255,255,255,0.08)"
              }}
            />
          ))}
        </div>

        {current.qr_code && (
          <div className="flex flex-col items-center gap-[1vh] mb-[1vh]">
            <div className="bg-white p-[0.8vh] rounded-[1vh] w-[16vh]">
              <img src={current.qr_code} alt="QR Code" className="w-full" />
            </div>
            <div className="text-[1.8vh] text-white/70 text-center leading-[1.4em]">
              錯過了？
              <br />
              掃這裡下載
            </div>
          </div>
        )}
      </div>

      <div className="z-10 mt-[1.5vh] text-[1.8vh] text-white/50">
        {timeAgo(current.created_at)}
        {recentWorks.length > 1 && `　·　${index + 1} / ${recentWorks.length}`}
      </div>

      <div className="z-10 mt-[3vh] text-[3vh] font-bold text-white">
        站到鏡頭前，叫醒 Reachy 一起拍照吧！
      </div>
    </div>
  );
}
