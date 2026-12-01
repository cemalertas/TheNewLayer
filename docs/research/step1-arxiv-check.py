"""The arXiv never-seen check of step 1: announcement feeds against the store. Read-only.

usage (from server/): uv run python -I ../docs/research/step1-arxiv-check.py var/tnl.db var/arxiv-check

For every feed file in the folder (``<date>-cs.xml``, ``<date>-eess.xml``, or the ``<date>-cs.txt``
id list saved on day 1) it prints how many ``new`` and ``cross`` ids the feed announced, how many
of them the store holds, and writes the absent ids to ``<file>.absent.txt``. Run it at least 24
hours after a feed was fetched; an id still absent then is a paper the intake never saw.
"""

import re
import sqlite3
import sys
from pathlib import Path

ITEM = re.compile(r"<item>(.*?)</item>", re.S)
LINK = re.compile(r"<link>https?://arxiv\.org/abs/([^<]+)</link>")
KIND = re.compile(r"<arxiv:announce_type>(.*?)</arxiv:announce_type>")


def feed_ids(path: Path) -> list[tuple[str, str]]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".txt":
        rows = [line.split("\t") for line in text.splitlines() if line and not line.startswith("#")]
        return [(row[0], row[1] if len(row) > 1 else "new") for row in rows]
    found = []
    for item in ITEM.findall(text):
        link, kind = LINK.search(item), KIND.search(item)
        if link and kind and kind.group(1) in ("new", "cross"):
            found.append((re.sub(r"v\d+$", "", link.group(1)), kind.group(1)))
    return found


def main() -> None:
    db, folder = sys.argv[1], Path(sys.argv[2])
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    stored = {row[0] for row in con.execute("select value from item_ids where scheme = 'arxiv'")}
    files = sorted(p for p in folder.iterdir() if p.suffix in (".xml", ".txt") and ".absent" not in p.name)
    for path in files:
        ids = feed_ids(path)
        absent = [(i, kind) for i, kind in ids if i not in stored]
        print(f"{path.name}: announced {len(ids)} (new and cross), stored {len(ids) - len(absent)}, absent {len(absent)}")
        if ids:
            out = path.with_name(path.name + ".absent.txt")
            out.write_text("".join(f"{i}\t{kind}\n" for i, kind in absent), encoding="utf-8")


if __name__ == "__main__":
    main()
