"""Local OCR statistics and page-topic selection, without content on stdout."""

import json
import re
from pathlib import Path

TOPICS = {
    "flooring": r"paviment|revestiment",
    "insulation": r"isolament|poliestireno|l[ãa] mineral",
    "windows": r"caixilh|vidro duplo",
    "hot_water": r"\bAQS\b|bomba de calor|[áa]guas? quentes?",
    "climate": r"ar condicionado|climatiza",
    "energy": r"energ[ée]tic|classe energ",
    "maintenance": r"manuten|conserva|limpeza",
    "rooms": r"divis[ãa]o|compartimento|[áa]rea [úu]til",
}


def main():
    root = Path("local/e2e_real")
    pages = json.loads((root / "DOC-003.paperless_pages.private.json").read_text())
    rows = []
    for page in pages:
        text = page["text"]
        words = re.findall(r"\b\w+\b", text)
        topics = {key: len(re.findall(pattern, text, re.I)) for key, pattern in TOPICS.items()}
        rows.append(
            {
                "physical_page": page["physical_page"],
                "characters": len(text),
                "words": len(words),
                "alphabetic_ratio": sum(c.isalpha() for c in text) / max(len(text), 1),
                "table_like_lines": sum(bool(re.search(r"\S\s{3,}\S", line)) for line in text.splitlines()),
                "topics": topics,
            }
        )
    output = root / "ocr_quality.private.json"
    output.write_text(
        json.dumps(
            {
                "pages": rows,
                "warning": "Character counts do not prove diagram/table accuracy; known omitted internal blank is not an error.",
            },
            indent=2,
        )
    )
    output.chmod(0o600)
    print(
        json.dumps(
            {
                "pages": len(rows),
                "topic_page_counts": {
                    topic: sum(row["topics"][topic] > 0 for row in rows) for topic in TOPICS
                },
                "pages_with_table_like_text": sum(row["table_like_lines"] > 0 for row in rows),
                "minimum_page_characters": min(row["characters"] for row in rows),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
