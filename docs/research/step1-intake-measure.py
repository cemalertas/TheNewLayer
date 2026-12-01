"""Read-only measurements for docs/research/step1-intake.md.

usage (from server/): uv run python -I ../docs/research/step1-intake-measure.py var/tnl.db SINCE_ISO [UNTIL_ISO]
Counts runs and items per source between SINCE and UNTIL (UTC ISO strings), late arrivals,
rejected records, versions and database size. Opens the database read-only.
"""

import os
import sqlite3
import sys
from datetime import datetime, timezone


def main() -> None:
    db, since = sys.argv[1], sys.argv[2]
    until = sys.argv[3] if len(sys.argv) > 3 else datetime.now(timezone.utc).isoformat()
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    hours = (datetime.fromisoformat(until) - datetime.fromisoformat(since)).total_seconds() / 3600
    print(f"window {since} .. {until} ({hours:.1f} h)")

    print("\n## runs per source")
    print("source | runs | ok | partial | failed | deferred/other | pages | new | seen again | versions | rejected")
    q = """
      select s.key, count(*), sum(r.outcome='ok'), sum(r.outcome='partial'), sum(r.outcome='failed'),
             sum(r.outcome not in ('ok','partial','failed')), sum(r.pages), sum(r.items_new),
             sum(r.items_seen_again), sum(r.versions), sum(r.rejected)
      from source_runs r join sources s on s.id = r.source_id
      where r.started_at >= ? and r.started_at < ?
      group by s.key order by s.key"""
    tot_new = 0
    for row in con.execute(q, (since, until)):
        tot_new += row[7] or 0
        print(" | ".join(str(x if x is not None else 0) for x in row))
    print(f"total new items: {tot_new}; per day: {tot_new / hours * 24 if hours else 0:.0f}")

    print("\n## failed or partial runs (latest error per source)")
    q = """
      select s.key, r.outcome, substr(coalesce(r.error,''),1,140), max(r.started_at)
      from source_runs r join sources s on s.id = r.source_id
      where r.started_at >= ? and r.started_at < ? and r.outcome in ('failed','partial')
      group by s.key, r.outcome order by s.key"""
    for row in con.execute(q, (since, until)):
        print(" | ".join(str(x) for x in row))

    print("\n## late arrivals (first seen > 4 days after published), items first seen in the window")
    q = """
      select s.key, count(*),
             sum(julianday(i.first_seen_at) - julianday(i.published_at) > 4)
      from items i join sources s on s.id = i.source_id
      where i.first_seen_at >= ? and i.first_seen_at < ? and i.published_at is not null
      group by s.key order by s.key"""
    for key, n, late in con.execute(q, (since, until)):
        print(f"{key} | {n} | {late} | {100 * (late or 0) / n:.1f}%")

    print("\n## rejected records (all time, unresolved)")
    cols = [r[1] for r in con.execute("PRAGMA table_info(rejected_records)")]
    where = "where resolved_at is null" if "resolved_at" in cols else ""
    for row in con.execute(
        f"select s.key, count(*) from rejected_records r join sources s on s.id = r.source_id {where} group by s.key"
    ):
        print(" | ".join(str(x) for x in row))

    print("\n## identifiers held by more than one item")
    print(con.execute(
        "select count(*) from (select scheme, value from item_ids group by scheme, value having count(distinct item_id) > 1)"
    ).fetchone()[0])

    print("\n## sizes")
    size = os.path.getsize(db)
    wal = db + "-wal"
    print(f"db {size / 1e6:.1f} MB; wal {os.path.getsize(wal) / 1e6 if os.path.exists(wal) else 0:.1f} MB")
    raw = con.execute("select coalesce(sum(length(raw)),0) from item_sources").fetchone()[0]
    print(f"item_sources.raw {raw / 1e6:.1f} MB")
    print("items", con.execute("select count(*) from items").fetchone()[0],
          "embeddings", con.execute("select count(*) from embeddings").fetchone()[0])


if __name__ == "__main__":
    main()
