// Cloudflare Worker: ежедневный Telegram-дайджест (08:00 МСК) + кнопка «Ещё новость».
// Переменные: BOT_TOKEN, CHAT_ID, WEBHOOK_SECRET, NEWS_KV (KV Namespace)

const MAX_NEWS = 10;

const FEEDS = [
  ["BleepingComputer", "https://www.bleepingcomputer.com/feed/", "en"],
  ["The Record", "https://therecord.media/feed", "en"],
  ["SecurityWeek", "https://www.securityweek.com/feed/", "en"],
  ["The Hacker News", "https://feeds.feedburner.com/TheHackersNews", "en"],
  ["Security Affairs", "https://securityaffairs.com/feed", "en"],
  ["Anti-Malware.ru", "https://www.anti-malware.ru/news/feed", "ru"],
  ["SecurityLab", "https://www.securitylab.ru/_services/export/rss/news/", "ru"],
  ["Xakep", "https://xakep.ru/feed/", "ru"],
  ["Хабр ИБ", "https://habr.com/ru/rss/hubs/infosecurity/articles/?fl=ru", "ru"],
];

const TOPIC = /breach|leak|hack|ransomware|stolen|steals?\b|cyber ?attack|data theft|extortion|утечк|утекл|взлом|хакер|кибератак|вымогател|похит|украл|слил/i;

const IGNORE_TITLE = /спецвыпуск|спецпроект|промокод|вебинар|sponsored|advertisement|partner content|paid post|webinar|whitepaper|buyer'?s guide|book a demo|growth ?hack/i;
const IGNORE_BODY = /\berid\b|на правах рекламы|партн[её]рск(?:ий|ая|ое|ие) материал|sponsored content|partner content|paid post/i;

const STOP = new Set([
  "после", "более", "данны", "утечк", "взлом", "хакер", "атака", "атаки", "атако",
  "кибер", "компа", "польз", "милли", "тысяч", "заяви", "сообщ", "через",
  "котор", "из-за", "получ", "похит", "украл", "вымог", "росси", "крупн", "новый",
  "новая", "новые", "челов", "клиен", "систе",
]);

const COMMON_LATIN = new Set([
  "data", "breac", "leak", "leaks", "hack", "hacke", "ranso", "cyber", "attac",
  "micro", "googl", "windo", "andro", "apple", "linux", "new", "the", "for",
  "milli", "confi", "serve", "cloud", "secur", "repor", "updat", "users", "stole",
  "alert", "warni", "criti", "flaw", "vulne", "patch", "group", "gang", "claim",
]);

const HTML_ENTITIES = {
  amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ",
  mdash: "—", ndash: "–", hellip: "…", laquo: "«", raquo: "»",
};

function decodeHtml(str) {
  return (str || "")
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/&#x([0-9a-f]+);/gi, (_, hex) => String.fromCodePoint(parseInt(hex, 16)))
    .replace(/&#(\d+);/g, (_, dec) => String.fromCodePoint(parseInt(dec, 10)))
    .replace(/&([a-z]+);/gi, (m, name) => HTML_ENTITIES[name.toLowerCase()] ?? m);
}

function escapeHtml(str) {
  return (str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function clean(text) {
  let s = decodeHtml(text).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  s = s.replace(/\s*(?:\[\.\.\.\]|\[…\]|Читать далее\.?|Read more\.?)\s*$/i, "");
  if (s.length <= 400) return s;
  const cut = s.slice(0, 400);
  const space = cut.lastIndexOf(" ");
  return (space > 0 ? cut.slice(0, space) : cut) + "…";
}

function tagText(block, tag) {
  const m = block.match(new RegExp(`<${tag}(?:\\s[^>]*)?>([\\s\\S]*?)<\\/${tag}>`, "i"));
  return m ? m[1].trim() : "";
}

function parseFeed(xml, source, lang, sinceMs, seen) {
  const items = [];
  const matches = xml.matchAll(/<item\b[^>]*>([\s\S]*?)<\/item>/gi);
  for (const m of matches) {
    const block = m[1];
    const title = decodeHtml(tagText(block, "title")).replace(/\s+/g, " ").trim();
    const link = decodeHtml(tagText(block, "link")).trim();
    const pubMs = Date.parse(decodeHtml(tagText(block, "pubDate")).trim());
    if (!title || !link || Number.isNaN(pubMs) || pubMs < sinceMs) continue;
    if (seen.has(link)) continue;
    const summary = clean(tagText(block, "description"));
    if (
      TOPIC.test(title) &&
      !IGNORE_TITLE.test(title) &&
      !IGNORE_BODY.test(title) &&
      !IGNORE_BODY.test(summary)
    ) {
      items.push({ title, link, source, lang, date: pubMs, summary });
    }
  }
  return items;
}

async function translateOne(text) {
  if (!text || !/[a-zA-Z]/.test(text)) return text;
  const url =
    "https://translate.googleapis.com/translate_a/single?" +
    new URLSearchParams({ client: "gtx", sl: "en", tl: "ru", dt: "t", q: text });
  try {
    const res = await fetch(url, { headers: { "User-Agent": "Mozilla/5.0" } });
    if (res.ok) {
      const data = await res.json();
      const out = (data[0] || []).map((p) => p[0] || "").join("");
      if (out && out.trim() !== text.trim()) return out;
    }
  } catch {}

  try {
    const mm =
      "https://api.mymemory.translated.net/get?" +
      new URLSearchParams({ q: text.slice(0, 500), langpair: "en|ru" });
    const res = await fetch(mm);
    if (res.ok) {
      const data = await res.json();
      const out = data?.responseData?.translatedText || "";
      if (data?.responseStatus === 200 && out && out.trim() !== text.trim()) {
        return decodeHtml(out);
      }
    }
  } catch {}
  return text;
}

async function translateBatch(texts) {
  const results = [...texts];
  const indices = [];
  for (let i = 0; i < texts.length; i++) {
    if (texts[i] && /[a-zA-Z]/.test(texts[i])) indices.push(i);
  }
  for (let i = 0; i < indices.length; i += 10) {
    const chunkIdx = indices.slice(i, i + 10);
    const chunk = chunkIdx.map((idx) => texts[idx].replace(/\n+/g, " ").trim());
    const joined = chunk.join("\n");
    const url =
      "https://translate.googleapis.com/translate_a/single?" +
      new URLSearchParams({ client: "gtx", sl: "en", tl: "ru", dt: "t", q: joined });
    let mapped = null;
    try {
      const res = await fetch(url, { headers: { "User-Agent": "Mozilla/5.0" } });
      if (res.ok) {
        const data = await res.json();
        const out = (data[0] || []).map((p) => p[0] || "").join("");
        const parts = out.split("\n").map((s) => s.trim());
        if (parts.length === chunk.length) mapped = parts;
      }
    } catch {}
    if (mapped) {
      chunkIdx.forEach((origIdx, k) => {
        if (mapped[k]) results[origIdx] = mapped[k];
      });
    } else {
      for (const origIdx of chunkIdx) {
        results[origIdx] = await translateOne(texts[origIdx]);
      }
    }
  }
  return results;
}

function keywords(title) {
  const words = (title.toLowerCase().match(/[a-zа-яё0-9][a-zа-яё0-9-]+/g) || [])
    .filter((w) => w.length > 2)
    .map((w) => w.slice(0, 5));
  const set = new Set();
  for (const w of words) {
    if (!STOP.has(w)) set.add(w);
  }
  return set;
}

function similar(a, b) {
  const common = [];
  for (const w of a) {
    if (b.has(w)) common.push(w);
  }
  if (common.some((w) => /^[a-z0-9-]+$/.test(w) && !/^\d+$/.test(w) && !COMMON_LATIN.has(w))) {
    return true;
  }
  const minLen = Math.min(a.size, b.size);
  return minLen > 0 && common.length >= 2 && common.length / minLen >= 0.4;
}

function cluster(items) {
  const groups = [];
  const sorted = [...items].sort((a, b) => a.date - b.date);
  for (const item of sorted) {
    item.keys = keywords(item.ru);
    let placed = false;
    for (const group of groups) {
      if (similar(item.keys, group[0].keys)) {
        group.push(item);
        placed = true;
        break;
      }
    }
    if (!placed) groups.push([item]);
  }
  groups.sort((g1, g2) => {
    const s1 = new Set(g1.map((i) => i.source)).size;
    const s2 = new Set(g2.map((i) => i.source)).size;
    if (s2 !== s1) return s2 - s1;
    const d1 = Math.max(...g1.map((i) => i.date));
    const d2 = Math.max(...g2.map((i) => i.date));
    return d2 - d1;
  });
  return groups;
}

function makeMessage(group, translatedSummary) {
  const best = group.find((i) => i.lang === "ru") || group[0];
  const links = new Map();
  for (const item of group) {
    if (!links.has(item.source)) links.set(item.source, item.link);
  }
  const sources = [...links.values()]
    .map((link, idx) => `<a href="${escapeHtml(link)}">${idx + 1}</a>`)
    .join(", ");
  const titleHtml = `<b>${escapeHtml(best.ru)}</b>`;
  const summaryHtml = translatedSummary ? escapeHtml(translatedSummary) : "";
  const text = summaryHtml ? `${titleHtml}\n\n${summaryHtml}` : titleHtml;
  return `${text}\n\nИсточники: ${sources}`;
}

async function tgApi(env, method, body) {
  return fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

async function runDigest(env) {
  const prev = env.NEWS_KV ? await env.NEWS_KV.get("news", "json") : null;
  const seenList = Array.isArray(prev?.seen) ? [...prev.seen] : [];
  const seen = new Set(seenList);
  const sinceMs = Date.now() - 24 * 60 * 60 * 1000;

  const feedResults = await Promise.allSettled(
    FEEDS.map(async ([source, url, lang]) => {
      const res = await fetch(url, {
        headers: { "User-Agent": "Mozilla/5.0 (news-digest-bot)" },
        signal: AbortSignal.timeout(10000),
      });
      if (!res.ok) throw new Error(`${source}: HTTP ${res.status}`);
      const xml = await res.text();
      return parseFeed(xml, source, lang, sinceMs, seen);
    })
  );

  const items = [];
  for (const r of feedResults) {
    if (r.status === "fulfilled") items.push(...r.value);
  }

  const enItems = items.filter((i) => i.lang === "en");
  const enTitles = await translateBatch(enItems.map((i) => i.title));
  enItems.forEach((item, idx) => {
    item.ru = enTitles[idx];
  });
  for (const item of items) {
    if (item.lang !== "en") item.ru = item.title;
  }

  const topGroups = cluster(items).slice(0, MAX_NEWS);
  const rawSummaries = topGroups.map((g) => {
    const best = g.find((i) => i.lang === "ru") || g[0];
    return best.lang === "en" ? best.summary : "";
  });
  const translatedSummaries = await translateBatch(rawSummaries);

  const messages = topGroups.map((g, idx) => {
    const best = g.find((i) => i.lang === "ru") || g[0];
    const sum = best.lang === "en" ? translatedSummaries[idx] : best.summary;
    return makeMessage(g, sum);
  });

  const day = new Date().toISOString().slice(0, 10).replace(/-/g, "");
  for (const g of topGroups) {
    for (const i of g) {
      if (!seen.has(i.link)) {
        seen.add(i.link);
        seenList.push(i.link);
      }
    }
  }

  if (env.NEWS_KV) {
    await env.NEWS_KV.put(
      "news",
      JSON.stringify({ day, news: messages, seen: seenList.slice(-300) })
    );
  }

  const text = messages[0] || "За последние сутки новых новостей о взломах и утечках не найдено.";
  const msg = {
    chat_id: env.CHAT_ID,
    text: text.slice(0, 4000),
    parse_mode: "HTML",
    disable_web_page_preview: true,
  };
  if (messages.length > 1) {
    msg.reply_markup = { inline_keyboard: [[{ text: "Ещё новость", callback_data: `${day}:1` }]] };
  }
  await tgApi(env, "sendMessage", msg);
}

export default {
  async scheduled(event, env) {
    await runDigest(env);
  },

  async fetch(request, env) {
    if (request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) {
      return new Response("forbidden", { status: 403 });
    }
    const query = (await request.json()).callback_query;
    if (!query || String(query.message?.chat.id) !== env.CHAT_ID) return new Response("ok");

    const [day, index] = query.data.split(":");
    const n = Number(index);
    let data = env.NEWS_KV ? await env.NEWS_KV.get("news", "json") : null;
    if (!data && env.NEWS_URL) {
      const response = await fetch(env.NEWS_URL);
      data = response.ok ? await response.json() : null;
    }

    if (!data || data.day !== day || !data.news[n]) {
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: query.id,
        text: "Эта подборка уже недоступна",
      });
      return new Response("ok");
    }

    await tgApi(env, "answerCallbackQuery", { callback_query_id: query.id });
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: env.CHAT_ID,
      message_id: query.message.message_id,
    });
    const message = {
      chat_id: env.CHAT_ID,
      text: data.news[n].slice(0, 4000),
      parse_mode: "HTML",
      disable_web_page_preview: true,
    };
    if (data.news[n + 1]) {
      message.reply_markup = {
        inline_keyboard: [[{ text: "Ещё новость", callback_data: `${day}:${n + 1}` }]],
      };
    }
    await tgApi(env, "sendMessage", message);
    return new Response("ok");
  },
};
