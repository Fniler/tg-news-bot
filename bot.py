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

# Частые слова не должны объединять разные новости
STOP = {
    "после", "более", "данны", "утечк", "взлом", "хакер", "атака", "атаки", "атако",
    "кибер", "компа", "польз", "милли", "тысяч", "заяви", "сообщ", "через",
    "котор", "из-за", "получ", "похит", "украл", "вымог", "росси", "крупн", "новый",
    "новая", "новые", "челов", "клиен", "систе",
}


# Общие латинские слова: по ним одним новости не объединяются
COMMON_LATIN = {
    "data", "breac", "leak", "hack", "hacke", "ranso", "cyber", "attac", "micro",
    "googl", "windo", "andro", "apple", "linux", "new", "the", "for",
}


def clean(text):
    """Убирает HTML и обрезает описание по целому слову."""
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text or "")).split())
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
        if title and link and date >= since and TOPIC.search(title):
            items.append({"title": title, "link": link, "source": source,
                          "lang": lang, "date": date,
                          "summary": clean(node.findtext("description"))})
    return items


def translate(text):
    """Бесплатный неофициальный адрес Google Переводчика. Ключ не нужен."""
    query = urllib.parse.urlencode(
        {"client": "gtx", "sl": "en", "tl": "ru", "dt": "t", "q": text})
    try:
        data = json.loads(fetch("https://translate.googleapis.com/translate_a/single?" + query))
        return "".join(part[0] for part in data[0] if part[0])
    except Exception as error:
        print("Перевод не удался:", error)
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
    sources = "\n".join(f"{name}: {link}" for name, link in links.items())
    summary = best["summary"]
    if summary and best["lang"] == "en":
        summary = translate(summary)
    text = f"{best['ru']}\n\n{summary}".strip()
    return f"{text}\n\nИсточники ({len(links)}):\n{sources}"


def send(text, button=None):
    token = os.environ["BOT_TOKEN"]
    data = {"chat_id": os.environ["CHAT_ID"], "text": text[:4000]}
    if button:
        data["reply_markup"] = json.dumps(
            {"inline_keyboard": [[{"text": "Ещё новость", "callback_data": button}]]})
    body = urllib.parse.urlencode(data)
    urllib.request.urlopen(
        f"https://api.telegram.org/bot{token}/sendMessage", body.encode(), timeout=30)


def main():
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    items, working = [], 0
    for source, url, lang in FEEDS:
        try:
            found = parse_feed(fetch(url), source, lang, since)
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
    messages = [make_message(g) for g in cluster(items)[:MAX_NEWS]]
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    with open("news.json", "w", encoding="utf-8") as file:
        json.dump({"day": day, "news": messages}, file, ensure_ascii=False, indent=1)

    text = messages[0] if messages else "За последние сутки новостей о взломах и утечках не найдено."
    button = f"{day}:1" if len(messages) > 1 else None
    if "--test" in sys.argv:
        print(f"\n{text}\nкнопка: {button}")
    else:
        send(text, button)


if __name__ == "__main__":
    main()
