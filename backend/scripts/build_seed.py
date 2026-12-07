"""Build the demo database that a fresh deployment starts with.

    python -m scripts.build_seed "Python tutorial" https://docs.python.org/3/tutorial/ 15

Crawls the site into a temporary database, then writes a compact copy to seed/docsage-seed.db.
"""
import asyncio
import os
import sqlite3
import sys
import tempfile
from pathlib import Path


async def main(name: str, url: str, max_pages: int) -> None:
    tmp = Path(tempfile.mkdtemp())
    os.environ["DOCSAGE_DATA_DIR"] = str(tmp)
    from app import config, db, ingest  # import after DOCSAGE_DATA_DIR is set

    db.init()
    col = db.create_collection(name)
    job = db.create_job(col["id"], url)
    await ingest.run_crawl_job(job, col["id"], url, max_pages)
    print(db.list_jobs(col["id"])[0])

    out = config.BACKEND_DIR / "seed" / "docsage-seed.db"
    out.parent.mkdir(exist_ok=True)
    out.unlink(missing_ok=True)
    with sqlite3.connect(config.DB_PATH) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("VACUUM INTO ?", (str(out),))  # single self-contained file, no WAL
    print(f"Wrote {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 15))
