"""Ежедневный Telegram-дайджест: самая повторяющаяся новость о взломах и утечках.

Только стандартная библиотека Python, платных сервисов и ключей нет.
"""
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

MAX_NEWS = 10  # сколько новостей доступно за день (первая + по кнопке)

# (название, адрес ленты, язык)
FEEDS = [
    ("BleepingComputer", "https://www.bleepingcomputer.com/feed/", "en"),
    ("The Record", "https://therecord.media/feed", "en"),
    ("SecurityWeek", "https://www.securityweek.com/feed/", "en"),
    ("The Hacker News", "https://feeds.feedburner.com/TheHackersNews", "en"),
    ("Security Affairs", "https://securityaffairs.com/feed", "en"),
    ("Anti-Malware.ru", "https://www.anti-malware.ru/news/feed", "ru"),
    ("SecurityLab", "https://www.securitylab.ru/_services/export/rss/news/", "ru"),
    ("Xakep", "https://xakep.ru/feed/", "ru"),
    ("Хабр ИБ", "https://habr.com/ru/rss/hubs/infosecurity/articles/?fl=ru", "ru"),
]

# Отбор по теме (по заголовку)
TOPIC = re.compile(
    r"breach|leak|hack|ransomware|stolen|steals?\b|cyber ?attack|data theft|extortion|"
    r"утечк|утекл|взлом|хакер|кибератак|вымогател|похит|украл|слил",
    re.IGNORECASE,
)

# Явные маркеры рекламы и промо (без обычных слов вроде «купить» или «акция»)
IGNORE_TITLE = re.compile(
    r"«хакер[а-я]*»|спецвыпуск|спецпроект|промокод|вебинар|лайфхак|"
    r"sponsored|advertisement|partner content|paid post|webinar|"
    r"whitepaper|buyer'?s guide|book a demo|life ?hack|growth ?hack",
    re.IGNORECASE,
)
IGNORE_BODY = re.compile(
    r"\berid\b|на правах рекламы|партн[её]рск(?:ий|ая|ое|ие) материал|"
    r"sponsored content|partner content|paid post",
    re.IGNORECASE,
)

# Частые слова не должны объединять разные новости
STOP = {
    "после", "более", "данны", "утечк", "взлом", "хакер", "атака", "атаки", "атако",
    "кибер", "компа", "польз", "милли", "тысяч", "заяви", "сообщ", "через",
    "котор", "из-за", "получ", "похит", "украл", "вымог", "росси", "крупн", "новый",
    "новая", "новые", "челов", "клиен", "систе",
}


# Общие латинские слова: по ним одним новости не объединяются
COMMON_LATIN = {
    "data", "breac", "leak", "leaks", "hack", "hacke", "ranso", "cyber", "attac",
    "micro", "googl", "windo", "andro", "apple", "linux", "new", "the", "for",
    "milli", "confi", "serve", "cloud", "secur", "repor", "updat", "users", "stole",
    "alert", "warni", "criti", "flaw", "vulne", "patch", "group", "gang", "claim",
}


def clean(text):
    """Убирает HTML, хвостовые [...] / 'Читать далее' и обрезает по целому слову."""
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text or "")).split())
    text = re.sub(r"\s*(?:\[\.\.\.\]|\[…\]|Читать далее\.?|Read more\.?)\s*$", "", text, flags=re.IGNORECASE)
    return text if len(text) <= 400 else text[:400].rsplit(" ", 1)[0] + "…"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (news-digest-bot)"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read()


def parse_feed(data, source, lang, since):
    items = []
    for node in ET.fromstring(data).iter("item"):
        title = html.unescape((node.findtext("title") or "").strip())
        link = (node.findtext("link") or "").strip()
        try:
            date = parsedate_to_datetime(node.findtext("pubDate"))
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        summary = clean(node.findtext("description"))
        if (
            title
            and link
            and date >= since
            and TOPIC.search(title)
            and not IGNORE_TITLE.search(title)
            and not IGNORE_BODY.search(title)
            and not IGNORE_BODY.search(summary)
        ):
            items.append({"title": title, "link": link, "source": source,
                          "lang": lang, "date": date,
                          "summary": summary})
    return items


def translate(text):
    """Бесплатный перевод через Google Translate с резервом через MyMemory."""
    if not text or not re.search(r"[a-zA-Z]", text):
        return text

    query = urllib.parse.urlencode(
        {"client": "gtx", "sl": "en", "tl": "ru", "dt": "t", "q": text})
    for attempt in range(2):
        try:
            data = json.loads(fetch("https://translate.googleapis.com/translate_a/single?" + query))
            translated = "".join(part[0] for part in data[0] if part[0])
            if translated and translated.strip() != text.strip():
                return translated
        except Exception as error:
            print(f"Google перевод попытка {attempt + 1} не удалась:", error)
        time.sleep(1)

    # Резервный бесплатный переводчик MyMemory (без ключа)
    try:
        mm_query = urllib.parse.urlencode({"q": text[:500], "langpair": "en|ru"})
        mm_data = json.loads(fetch("https://api.mymemory.translated.net/get?" + mm_query))
        if mm_data.get("responseStatus") == 200:
            translated = mm_data.get("responseData", {}).get("translatedText", "")
            if translated and translated.strip() != text.strip():
                return html.unescape(translated)
    except Exception as error:
        print("MyMemory перевод не удался:", error)

    return text


def keywords(title):
    words = re.findall(r"[a-zа-яё0-9][a-zа-яё0-9-]+", title.lower())
    return {w[:5] for w in words if len(w) > 2} - STOP


def similar(a, b):
    common = a & b
    # Совпало название латиницей (обычно это компания)
    if any(re.fullmatch(r"[a-z0-9-]+", w) and not w.isdigit() and w not in COMMON_LATIN
           for w in common):
        return True
    return len(common) >= 2 and len(common) / min(len(a), len(b)) >= 0.4


def cluster(items):
    groups = []
    for item in sorted(items, key=lambda x: x["date"]):
        item["keys"] = keywords(item["ru"])
        for group in groups:
            if similar(item["keys"], group[0]["keys"]):
                group.append(item)
                break
        else:
            groups.append([item])
    # Сначала по числу разных источников, потом по свежести
    groups.sort(key=lambda g: (len({i["source"] for i in g}), max(i["date"] for i in g)),
                reverse=True)
    return groups


def make_message(group):
    best = next((i for i in group if i["lang"] == "ru"), group[0])
    links = {}
    for item in group:
        links.setdefault(item["source"], item["link"])
    sources = ", ".join(
        f'<a href="{html.escape(link, quote=True)}">{idx}</a>'
        for idx, link in enumerate(links.values(), 1)
    )
    summary = best["summary"]
    if summary and best["lang"] == "en":
        summary = translate(summary)
        time.sleep(0.5)
    title_html = f"<b>{html.escape(best['ru'])}</b>"
    summary_html = html.escape(summary) if summary else ""
    text = f"{title_html}\n\n{summary_html}".strip()
    return f"{text}\n\nИсточники: {sources}"


def send(text, button=None):
    token = os.environ["BOT_TOKEN"]
    data = {
        "chat_id": os.environ["CHAT_ID"],
        "text": text[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }
    if button:
        data["reply_markup"] = json.dumps(
            {"inline_keyboard": [[{"text": "Ещё новость", "callback_data": button}]]})
    body = urllib.parse.urlencode(data)
    urllib.request.urlopen(
        f"https://api.telegram.org/bot{token}/sendMessage", body.encode(), timeout=30)


def load_seen():
    """Загружает ссылки уже отправленных ранее новостей из news.json."""
    if not os.path.exists("news.json"):
        return []
    try:
        with open("news.json", "r", encoding="utf-8") as file:
            prev = json.load(file)
        seen = list(prev.get("seen", []))
        for msg in prev.get("news", []):
            for url in re.findall(r'href="([^"]+)"|https?://[^\s<>"\']+', msg):
                if url not in seen:
                    seen.append(url)
        return seen
    except Exception:
        return []


def main():
    is_test = "--test" in sys.argv
    seen_list = load_seen()
    seen = set(seen_list)

    since = datetime.now(timezone.utc) - timedelta(hours=24)
    items, working = [], 0
    for source, url, lang in FEEDS:
        try:
            found = parse_feed(fetch(url), source, lang, since)
            if not is_test:
                found = [i for i in found if i["link"] not in seen]
            items += found
            working += 1
            print(f"OK  {source}: {len(found)}")
        except Exception as error:
            print(f"ОШИБКА  {source}: {error}")

    if not working:
        sys.exit("Ни одна лента не открылась")

    for item in items:
        if item["lang"] == "en":
            item["ru"] = translate(item["title"])
            time.sleep(0.5)
        else:
            item["ru"] = item["title"]

    # Первую новость присылаем сразу, остальные ждут нажатия кнопки
    top_groups = cluster(items)[:MAX_NEWS]
    messages = [make_message(g) for g in top_groups]
    day = datetime.now(timezone.utc).strftime("%Y%m%d")

    if not is_test:
        for g in top_groups:
            for i in g:
                if i["link"] not in seen:
                    seen.add(i["link"])
                    seen_list.append(i["link"])
        with open("news.json", "w", encoding="utf-8") as file:
            json.dump(
                {"day": day, "news": messages, "seen": seen_list[-300:]},
                file,
                ensure_ascii=False,
                indent=1,
            )

    text = messages[0] if messages else "За последние сутки новых новостей о взломах и утечках не найдено."
    button = f"{day}:1" if len(messages) > 1 else None
    if is_test:
        print(f"\n{text}\nкнопка: {button}")
    else:
        send(text, button)


if __name__ == "__main__":
    main()
