from pathlib import Path

KNOWLEDGE_FILE = Path(__file__).resolve().parent.parent / "knowledge.md"


def load_knowledge() -> str:
    return KNOWLEDGE_FILE.read_text(encoding="utf-8")
