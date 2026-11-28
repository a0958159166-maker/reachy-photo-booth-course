/**
 * 拍照亭改造：生圖等待時的風格名稱和趣味小知識。
 * 風格 id 來自風格 API，用關鍵字比對，新增風格不用改這裡也不會壞（會顯示通用小知識）。
 */

type StyleInfo = { name: string; facts: string[] };

const STYLES: { match: RegExp; info: StyleInfo }[] = [
  {
    match: /anime/,
    info: {
      name: "日系動漫",
      facts: [
        "日本動畫常常「一張圖撐兩格、三格」，一秒 24 格其實只畫 8～12 張。",
        "大眼睛的畫法受到漫畫之神手塚治虫很大的影響。"
      ]
    }
  },
  {
    match: /water/,
    info: {
      name: "水彩畫",
      facts: [
        "透明水彩的白色，通常是刻意留下的紙張本身的白。",
        "水彩靠水的流動和暈染，畫錯了很難蓋掉，下筆要很果斷。"
      ]
    }
  },
  {
    match: /oil/,
    info: {
      name: "油畫",
      facts: [
        "油畫顏料乾得很慢，畫家可以花好幾天一層一層慢慢疊色。",
        "15 世紀的法蘭德斯畫家范艾克，讓油畫技法大放異彩。"
      ]
    }
  },
  {
    match: /pencil|sketch/,
    info: {
      name: "鉛筆素描",
      facts: [
        "鉛筆芯其實是石墨加黏土，裡面根本沒有鉛。",
        "鉛筆上的 H 代表硬、B 代表黑，2B 比 HB 更軟也更黑。"
      ]
    }
  },
  {
    match: /3d|cartoon/,
    info: {
      name: "3D 卡通",
      facts: [
        "1995 年的《玩具總動員》，是世界上第一部全電腦動畫長片。",
        "3D 動畫的毛髮、水花，常常要用物理模擬一根一根算出來。"
      ]
    }
  },
  {
    match: /pixel/,
    info: {
      name: "像素藝術",
      facts: [
        "早期遊戲機的記憶體很小，角色常常只有 16×16 個像素。",
        "像素藝術的魅力在於：每一個點都是畫家親手決定的。"
      ]
    }
  },
  {
    match: /cyber/,
    info: {
      name: "賽博龐克",
      facts: [
        "「Cyberpunk」這個詞來自 1980 年代的科幻小說。",
        "霓虹燈、雨夜和超高大樓，是賽博龐克最經典的三個元素。"
      ]
    }
  },
  {
    match: /ink|shui|chinese/,
    info: {
      name: "中國水墨",
      facts: [
        "水墨畫講究「墨分五色」：焦、濃、重、淡、清。",
        "留白也是畫的一部分，常用來表現天空、水面或雲霧。"
      ]
    }
  },
  {
    match: /ukiyo/,
    info: {
      name: "浮世繪",
      facts: [
        "浮世繪是日本江戶時代的木版畫，當時是平民也買得起的流行藝術。",
        "梵谷很喜歡浮世繪，還親手臨摹過好幾幅。"
      ]
    }
  },
  {
    match: /pop/,
    info: {
      name: "普普藝術",
      facts: [
        "安迪・沃荷把罐頭湯和明星照片變成了藝術品。",
        "普普藝術愛用鮮豔的色塊和網點，靈感來自廣告和漫畫。"
      ]
    }
  },
  {
    match: /comic|marvel|american/,
    info: {
      name: "美式漫畫",
      facts: [
        "美式漫畫常用粗黑的描線和強烈的明暗對比，表現英雄的力量感。",
        "早期漫畫印刷用小圓點疊出顏色，這些網點後來變成一種風格。"
      ]
    }
  },
  {
    match: /clay/,
    info: {
      name: "黏土動畫",
      facts: [
        "黏土動畫要一格一格移動黏土再拍照，一秒動畫常常要拍好幾十張。",
        "很多黏土角色裡面藏著金屬骨架，才能擺出各種姿勢。"
      ]
    }
  },
  {
    match: /film|vintage|retro/,
    info: {
      name: "復古底片",
      facts: [
        "底片的顆粒感，來自感光乳劑裡一顆顆的銀鹽晶體。",
        "以前一捲底片通常只能拍 24 或 36 張，每一張都要很珍惜。"
      ]
    }
  },
  {
    match: /poly/,
    info: {
      name: "低多邊形",
      facts: [
        "低多邊形風格用很少的三角形拼出形狀，早期 3D 遊戲就長這樣。",
        "三角形是電腦繪圖最基本的單位，再複雜的模型都是由它組成的。"
      ]
    }
  },
  {
    match: /glass/,
    info: {
      name: "彩繪玻璃",
      facts: [
        "中世紀教堂的彩繪玻璃，是用鉛條把一片片彩色玻璃接起來的。",
        "彩繪玻璃要靠光穿透才會發光，白天和晚上看起來完全不同。"
      ]
    }
  }
];

export const GENERAL_FACTS = [
  "生圖全部在這台 DGX Spark 上完成，不需要雲端的算力。",
  "Reachy 的大腦是 gpt-oss-20b，一個約 210 億參數的語言模型。",
  "換風格的 AI 經過加速，只要 4 步就能畫完一張圖。",
  "Reachy 聽你說話用的是 NVIDIA Riva 語音辨識。",
  "這台 DGX Spark 大約便當盒大小，裡面有 128 GB 的記憶體。"
];

export function getStyleInfo(styleId: string | null): StyleInfo | null {
  if (!styleId) return null;
  const id = styleId.toLowerCase();
  return STYLES.find((s) => s.match.test(id))?.info ?? null;
}
