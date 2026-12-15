"""Поиск и чтение публичных страниц без ключей API."""
import asyncio
import json
import logging
import socket
from ipaddress import ip_address
from urllib.parse import parse_qs, urljoin, urlsplit

import aiohttp
from lxml import etree, html
from yarl import URL

log = logging.getLogger("ultron")


def public_socket(addr):
    # Проверяем адрес именно при подключении, в том числе после редиректа.
    family, kind, proto, _, endpoint = addr
    ip = ip_address(endpoint[0])
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        raise OSError("непубличный адрес")
    return socket.socket(family, kind, proto)


async def download(url: str, **params) -> tuple[bytes, str, str]:
    link = URL(url).update_query(params)
    headers = {"User-Agent": "Mozilla/5.0 (compatible; VegaBot/1.0; +https://github.com/WhIteGh0s1/ultron-bot)"}
    async with asyncio.timeout(10), aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(socket_factory=public_socket), headers=headers,
            cookie_jar=aiohttp.DummyCookieJar()) as http:
        for _ in range(5):
            if link.scheme not in ("http", "https") or not link.host or link.user is not None or link.port not in (80, 443):
                raise ValueError("недопустимая ссылка")
            async with http.get(link, allow_redirects=False) as r:
                if r.status in (301, 302, 303, 307, 308):
                    link = link.join(URL(r.headers["Location"]))
                    continue
                r.raise_for_status()
                data = bytearray()
                async for part in r.content.iter_chunked(65536):
                    data.extend(part)
                    if len(data) >= 2 * 1024 * 1024:
                        break
                return bytes(data), r.content_type, r.charset or "utf-8"
    raise ValueError("слишком много перенаправлений")


def clean(text: str) -> str:
    return " ".join(text.split())


async def web_search(query: str) -> str:
    out = []
    try:
        raw, _, enc = await download("https://html.duckduckgo.com/html/", q=query)
        page = html.fromstring(raw.decode(enc, "replace"))
        for item in page.find_class("result"):
            links = item.find_class("result__a")
            if not links or item.find_class("result--ad"):
                continue
            href = urljoin("https://duckduckgo.com", links[0].get("href", ""))
            url = parse_qs(urlsplit(href).query).get("uddg", [href])[0]
            snippets = item.find_class("result__snippet")
            snippet = clean(snippets[0].text_content()) if snippets else ""
            out.append(f"{clean(links[0].text_content())[:200]} — {snippet[:500]}\n{url}")
            if len(out) == 5:
                break
    except Exception as e:
        log.warning("DuckDuckGo: %s", type(e).__name__)
    if out:
        return "\n".join(out)
    # При пустой выдаче или капче пробуем Википедию, включая английскую.
    for lang in ("ru", "en"):
        try:
            raw, _, _ = await download(f"https://{lang}.wikipedia.org/w/api.php", action="query", format="json",
                                       generator="search", gsrsearch=query, gsrlimit=3, prop="extracts|info",
                                       exintro=1, explaintext=1, exlimit=3, inprop="url", formatversion=2)
            for hit in json.loads(raw).get("query", {}).get("pages", []):
                if hit.get("extract"):
                    out.append(f"[{lang}] {hit['title']} — {clean(hit['extract'])[:700]}\n{hit.get('fullurl', '')}")
            if out:
                break
        except Exception as e:
            log.warning("Википедия %s: %s", lang, type(e).__name__)
    return "\n".join(out) or "ничего не нашлось"


async def news_search(query: str) -> str:
    try:
        raw, _, _ = await download("https://news.google.com/rss/search", q=query, hl="ru", gl="RU", ceid="RU:ru")
        root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))
        out = []
        for item in root.findall("./channel/item")[:8]:
            title = clean(item.findtext("title", ""))
            if title:
                out.append(f"{item.findtext('pubDate', '')} | {title}\n{item.findtext('link', '')}")
        return "\n".join(out) or "новостей не нашлось"
    except Exception as e:
        log.warning("Google News: %s", type(e).__name__)
        return "не удалось получить новости"


async def fetch_page(url: str) -> str:
    try:
        raw, mime, enc = await download(url)
        if mime not in ("text/html", "application/xhtml+xml", "text/plain"):
            return "не текстовая страница"
        text = raw.decode(enc, "replace")
        if mime != "text/plain":
            page = html.fromstring(text)
            for node in page.xpath("//script|//style|//noscript|//svg|//nav|//footer|//template|//*[@hidden]"):
                node.drop_tree()
            text = " ".join(page.itertext())
        return clean(text)[:8000] or "на странице нет текста"
    except Exception as e:
        log.warning("чтение страницы: %s", type(e).__name__)
        return "не удалось открыть страницу"
