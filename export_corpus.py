import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INDEX = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))
ARTICLES = ROOT / "articles"


def main() -> None:
    rows = []
    missing = []
    empty = []
    for meta in INDEX["articles"]:
        path = ARTICLES / f"{meta['aid']}.json"
        if not path.exists():
            missing.append(meta["aid"])
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        body = record.get("body") or ""
        if not body and not meta.get("is_deleted"):
            empty.append(meta["aid"])
        rows.append(
            {
                "aid": meta["aid"],
                "title": meta["title"],
                "published_at": meta["published_at"],
                "digest": meta["digest"],
                "link": meta["link"],
                "is_deleted": meta["is_deleted"],
                "body_chars": len(body),
                "body": body,
            }
        )

    corpus = {
        "account": INDEX["account"],
        "article_count": len(rows),
        "missing": missing,
        "empty_body": empty,
        "articles": rows,
    }
    (ROOT / "corpus.json").write_text(
        json.dumps(corpus, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (ROOT / "corpus.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "aid",
                "title",
                "published_at",
                "digest",
                "link",
                "is_deleted",
                "body_chars",
                "body",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)
    print(
        json.dumps(
            {
                "saved": len(rows),
                "missing": missing,
                "empty_body": empty,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
