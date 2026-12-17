"""Bluebonnet｜集荷口（Readers）

どの取得口も、同じ形の「荷物」のリストを返す。
  {"key": 重複判定に使う一意の値, "title": 題, "date": "YYYY-MM-DD" か "",
   "url": 原文へのリンク, "summary": 短い紹介（なくてもよい）,
   "image": 記事ごとの絵のURL（フィードにあれば。なければ ""）}

- feed：RSS／Atom を読む（Feed Reader）
- nest：GitHub の巣のフォルダから .md を拾う（Nest Reader）
取得口を足すときは、ここに関数を一つ増やして READERS に登録する。
"""
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = {"User-Agent": "Bluebonnet-delivery (+https://github.com/ittekiou/Bluebonnet)"}


def http_get(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _strip_tags(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", s).strip()


# ---------- Feed Reader ----------
MEDIA = "{http://search.yahoo.com/mrss/}"
IMG_EXT = re.compile(r"\.(png|jpe?g|gif|webp)(\?|$)", re.I)


def _first_img(html):
    m = re.search(r"<img[^>]+src=[\"']([^\"']+)[\"']", html or "", re.I)
    return m.group(1) if m else ""


def _pick_image(node, links, html):
    """記事ごとの絵：enclosure（画像）→ media:thumbnail／media:content → 本文の最初の img"""
    for href, typ in links:
        if href and ((typ or "").startswith("image/") or (not typ and IMG_EXT.search(href))):
            return href
    for t in (MEDIA + "thumbnail", MEDIA + "content"):
        m = node.find(t)
        if m is not None and m.get("url") and (m.get("medium", "image") == "image"):
            return m.get("url")
    return _first_img(html)


def parse_feed(xml_bytes):
    root = ET.fromstring(xml_bytes)
    items = []
    tag = root.tag.lower()
    if tag.endswith("feed"):  # Atom
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for e in root.findall("a:entry", ns):
            link = ""
            for l in e.findall("a:link", ns):
                if l.get("rel", "alternate") == "alternate":
                    link = l.get("href", "")
                    break
            eid = (e.findtext("a:id", default="", namespaces=ns) or link).strip()
            date = (e.findtext("a:published", default="", namespaces=ns)
                    or e.findtext("a:updated", default="", namespaces=ns) or "")[:10]
            summ = e.findtext("a:summary", default="", namespaces=ns) or \
                e.findtext("a:content", default="", namespaces=ns) or ""
            encl = [(l.get("href", ""), l.get("type", "")) for l in e.findall("a:link", ns)
                    if l.get("rel") == "enclosure"]
            html = e.findtext("a:content", default="", namespaces=ns) or summ
            items.append({"key": eid, "title": (e.findtext("a:title", default="", namespaces=ns) or "").strip(),
                          "date": date, "url": link, "summary": _strip_tags(summ),
                          "image": _pick_image(e, encl, html)})
    elif tag == "rss" or tag.endswith("}rss") or root.find("channel") is not None:  # RSS 2.0
        from email.utils import parsedate_to_datetime
        for it in root.iter("item"):
            link = (it.findtext("link") or "").strip()
            guid = (it.findtext("guid") or link).strip()
            d = it.findtext("pubDate") or ""
            try:
                d = parsedate_to_datetime(d).strftime("%Y-%m-%d") if d else ""
            except Exception:
                d = ""
            encl = [(en.get("url", ""), en.get("type", "")) for en in it.findall("enclosure")]
            html = it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or it.findtext("description") or ""
            items.append({"key": guid, "title": (it.findtext("title") or "").strip(),
                          "date": d, "url": link, "summary": _strip_tags(it.findtext("description")),
                          "image": _pick_image(it, encl, html)})
    else:
        raise ValueError(f"対応していないフィードの形式です：{root.tag}")
    return items


def read_feed(src, gh_token=None):
    return parse_feed(http_get(src["url"]))


# ---------- Nest Reader ----------
FRONT = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def md_meta(text, path):
    """Markdown から題・日付・短い紹介を拾う（AIは呼ばない）"""
    title, date = "", ""
    body = text
    m = FRONT.match(text)
    if m:
        for line in m.group(1).splitlines():
            k, _, v = line.partition(":")
            k, v = k.strip().lower(), v.strip().strip('"').strip("'")
            if k == "title" and v:
                title = v
            elif k == "date" and v:
                date = v[:10]
        body = text[m.end():]
    if not title:
        h = re.search(r"^#\s+(.+)$", body, re.M)
        if h:
            title = h.group(1).strip()
    name = os.path.basename(path)
    if not date:
        d = re.search(r"(\d{4})[-_.]?(\d{2})[-_.]?(\d{2})", name)
        if d:
            date = "-".join(d.groups())
    if not title:
        title = os.path.splitext(name)[0]
    skip_date = re.compile(r"^\d{4}年\d{1,2}月\d{1,2}日")
    lines = [l.strip() for l in body.splitlines()
             if l.strip() and not l.lstrip().startswith(("#", ">", "|", "---", "```", "!["))]
    # 冒頭の日付行と署名行（例：「2026年11月5日」「響詠｜Kyoei」）は紹介文から外す
    while lines and (skip_date.match(lines[0]) or re.fullmatch(r"\S+｜[A-Za-z]+", lines[0])):
        lines.pop(0)
    summary = re.sub(r"[*_`\[\]]", "", " ".join(lines))[:200]
    return title, date, summary


def read_nest(src, gh_token=None):
    repo, branch, prefix = src["repo"], src.get("branch", "main"), src["path"]
    api = f"https://api.github.com/repos/{repo}/git/trees/{urllib.parse.quote(branch)}?recursive=1"
    headers = {"Accept": "application/vnd.github+json"}
    if gh_token:
        headers["Authorization"] = f"Bearer {gh_token}"
    tree = json.loads(http_get(api, headers))
    if tree.get("truncated"):
        raise RuntimeError(f"{repo} のファイル一覧が途中で切れています（不完全な集荷なので見送り）")
    if "tree" not in tree:
        raise RuntimeError(f"{repo} のファイル一覧を取得できませんでした")
    items = []
    for t in tree.get("tree", []):
        p = t.get("path", "")
        if t.get("type") != "blob" or not p.startswith(prefix) or not p.lower().endswith(".md"):
            continue
        if os.path.basename(p).lower() in ("readme.md", "index.md"):
            continue
        if src.get("pages_base"):  # GitHub Pages の表示用ページ（.md → .html）
            url = src["pages_base"].rstrip("/") + "/" + urllib.parse.quote(p[:-3] + ".html")
        else:
            url = f"https://github.com/{repo}/blob/{branch}/{urllib.parse.quote(p)}"
        items.append({"key": f"{repo}@{p}", "path": p, "title": "", "date": "", "summary": "", "url": url})
    return items


def fill_nest_item(src, item):
    """新着と判定されたものだけ、本文を読んで題と日付を埋める"""
    raw = f"https://raw.githubusercontent.com/{src['repo']}/{src.get('branch','main')}/{urllib.parse.quote(item['path'])}"
    text = http_get(raw).decode("utf-8", "replace")
    item["title"], item["date"], item["summary"] = md_meta(text, item["path"])
    return item


READERS = {"feed": read_feed, "nest": read_nest}
