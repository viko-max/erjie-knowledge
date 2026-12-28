from __future__ import annotations

import html
import json
import re
from pathlib import Path

from src.paths import ARTICLES_DIR, CLEAN_DIR

AUTHOR_HEAD_RE = re.compile(r"^(作者|文)\s*[|｜丨]\s*")
AUTHOR_NAMES = tuple(
    sorted(
        (
            "马文佩",
            "罗雅丽",
            "周荣旺",
            "周彦武",
            "刘佳艺",
            "毛心如",
            "郑森鸿",
            "孙然",
            "陈晨",
            "苏涵",
            "罗弋",
            "丛末",
            "刘闻",
        ),
        key=len,
        reverse=True,
    )
)
NOISE_RE = re.compile(
    r"(预览时标签不可点|Scan to Follow|在小说阅读器读本章|在公众号小说中沉浸阅读)"
)
SPACE_RE = re.compile(r"[ \t]+")
MULTI_NL_RE = re.compile(r"\n{3,}")
CAPTION_RE = re.compile(
    r"(图源[^\n。]{0,80}?(?:官网|来源|截图|论文《[^》]+》(?:\s*https://\S+)?|https://\S+))"
)
SECTION_RE = re.compile(
    r"(0[1-9])\s+"
    r"("
    r"[^\n。]{4,48}?(?:」|？)"
    r"|"
    r"[^\n。]{6,28}?(?=(?:在|这|对于|如果|但|而|那么|不过|于是|买|据)[\u4e00-\u9fffA-Za-z])"
    r")"
    r"(?=[\u4e00-\u9fffA-Za-z「《])"
)
SENTENCE_RE = re.compile(r".+?(?:[。！？]|$)")


def normalize_text(text: str) -> str:
    text = html.unescape(text or "")
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = text.replace("\u3000", " ")
    lines = []
    for raw in text.splitlines():
        line = SPACE_RE.sub(" ", raw).strip()
        if not line or NOISE_RE.search(line):
            continue
        lines.append(line)
    return MULTI_NL_RE.sub("\n\n", "\n".join(lines)).strip()


def drop_duplicate_body(text: str) -> str:
    compact = re.sub(r"\s+", "", text)
    if len(compact) < 200:
        return text
    half = len(compact) // 2
    if compact[:half] == compact[half : half * 2]:
        # Keep the first copy using original line structure when possible.
        marker = text.find(text.strip()[:40])
        second = text.find(text.strip()[:40], marker + 40)
        if second > 0:
            return text[:second].strip()
    return text


def pack_sentences(text: str, target: int = 180) -> list[str]:
    sentences = [item.strip() for item in SENTENCE_RE.findall(text) if item.strip()]
    if not sentences:
        return [text] if text.strip() else []
    paras: list[str] = []
    buf = ""
    for sent in sentences:
        if buf and len(buf) + len(sent) > target:
            paras.append(buf)
            buf = sent
        else:
            buf += sent
    if buf:
        paras.append(buf)
    return paras


def restore_paragraphs(text: str) -> str:
    if text.count("\n") >= 8:
        return MULTI_NL_RE.sub("\n\n", text).strip()
    text = re.sub(r"(编者按[：:])", r"\n\n\1", text)
    text = CAPTION_RE.sub(lambda match: f"\n\n{match.group(1).strip()}\n\n", text)
    text = SECTION_RE.sub(r"\n\n\1 \2\n\n", text)
    blocks = [block.strip() for block in re.split(r"\n{2,}", text) if block.strip()]
    out: list[str] = []
    for block in blocks:
        if block.startswith("图源") or re.match(r"^0[1-9]\s+", block):
            out.append(block)
            continue
        out.extend(pack_sentences(block))
    return "\n\n".join(out).strip()


def extract_author(text: str) -> tuple[str, str]:
    match = AUTHOR_HEAD_RE.match(text)
    if not match:
        return "", text
    rest = text[match.end() :]
    names: list[str] = []
    while rest:
        rest = rest.lstrip(" 、,，")
        found = next((name for name in AUTHOR_NAMES if rest.startswith(name)), None)
        if not found:
            break
        if not names or names[-1] != found:
            names.append(found)
        rest = rest[len(found) :]
        if rest.startswith("作者") or AUTHOR_HEAD_RE.match(rest):
            rest = AUTHOR_HEAD_RE.sub("", rest, count=1)
    return " ".join(names), rest.lstrip()


def clean_article(record: dict) -> dict | None:
    if record.get("is_deleted"):
        return None
    body = normalize_text(record.get("body") or "")
    body = drop_duplicate_body(body)
    author, body = extract_author(body)
    body = restore_paragraphs(body)
    if not body:
        return None
    return {
        "aid": record["aid"],
        "title": record["title"],
        "digest": normalize_text(record.get("digest") or ""),
        "link": record["link"],
        "published_at": record.get("published_at"),
        "author": author,
        "body": body,
        "body_chars": len(body),
    }


def clean_all() -> list[dict]:
    CLEAN_DIR.mkdir(exist_ok=True)
    cleaned: list[dict] = []
    for path in sorted(ARTICLES_DIR.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        item = clean_article(record)
        if item is None:
            continue
        cleaned.append(item)
        (CLEAN_DIR / f"{item['aid']}.json").write_text(
            json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        markdown = (
            f"# {item['title']}\n\n"
            f"- 作者: {item['author'] or '未知'}\n"
            f"- 发布时间: {item['published_at']}\n"
            f"- 原文: {item['link']}\n"
            f"- 摘要: {item['digest']}\n\n"
            f"{item['body']}\n"
        )
        (CLEAN_DIR / f"{item['aid']}.md").write_text(markdown, encoding="utf-8")
    (CLEAN_DIR / "index.json").write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return cleaned


if __name__ == "__main__":
    items = clean_all()
    print(f"cleaned {len(items)}")
