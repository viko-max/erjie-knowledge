import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INDEX = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))
BY_LINK = {item["link"]: item for item in INDEX["articles"]}
ARTICLES = ROOT / "articles"
ARTICLES.mkdir(exist_ok=True)


def save_batch(path: Path) -> None:
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload["value"] if isinstance(payload, dict) and "value" in payload else payload
    for item in items:
        meta = BY_LINK[item["link"]]
        body = item.get("text") or ""
        record = {
            **meta,
            "fetch_status": item.get("status"),
            "body_chars": len(body),
            "fetch_deleted": item.get("deleted"),
            "body": body,
        }
        (ARTICLES / f"{meta['aid']}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        markdown = (
            f"# {meta['title']}\n\n"
            f"- 发布时间: {meta['published_at']}\n"
            f"- 原文: {meta['link']}\n"
            f"- 摘要: {meta['digest']}\n\n"
            f"{body}\n"
        )
        (ARTICLES / f"{meta['aid']}.md").write_text(markdown, encoding="utf-8")
        print(f"{meta['aid']}\t{len(body)}\t{meta['title']}")


if __name__ == "__main__":
    save_batch(Path(sys.argv[1]))
