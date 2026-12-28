from src.chunk import chunk_all
from src.clean import clean_all
from src.index import build_index


def main() -> None:
    cleaned = clean_all()
    chunks = chunk_all()
    meta = build_index()
    print(
        f"built articles={len(cleaned)} chunks={len(chunks)} "
        f"model={meta['model']} dim={meta['vector_dim']}"
    )


if __name__ == "__main__":
    main()
