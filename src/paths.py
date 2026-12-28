from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARTICLES_DIR = ROOT / "articles"
CLEAN_DIR = ROOT / "clean"
CHUNKS_DIR = ROOT / "chunks"
INDEX_DIR = ROOT / "index"
CATALOG_PATH = ROOT / "index.json"
INDEX_DB = INDEX_DIR / "kb.sqlite"
VECTORS_PATH = INDEX_DIR / "vectors.npy"
MODEL_NAME = "qwen3-embedding-8b"
