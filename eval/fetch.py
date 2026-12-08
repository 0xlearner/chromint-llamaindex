"""Fetch every eval URL once over plain HTTP (no browser) and store the
response. Writes eval/data/responses.jsonl.gz.

    python eval/fetch.py
"""

from __future__ import annotations

import asyncio
import gzip
import json
from pathlib import Path
from urllib.parse import urlsplit

from chromint import ChromintError
from chromint.http import Client

from chromint_llamaindex.content import to_markdown
from chromint_llamaindex.pool import HostPool, retrying

DATA = Path(__file__).parent / "data"


async def main() -> None:
    rows = [json.loads(line) for line in (DATA / "urls.jsonl").open()]
    out_path = DATA / "responses.jsonl.gz"
    kept: dict[str, dict] = {}
    if out_path.exists():  # re-run: only fetch what failed before
        for line in gzip.open(out_path, "rt"):
            r = json.loads(line)
            if "error" not in r:
                kept[r["url"]] = r
        rows = [r for r in rows if r["url"] not in kept]
        print(f"{len(kept)} kept, {len(rows)} to fetch")
    client = Client(chrome="latest", os="linux", timeout=20, max_body=4 << 20)
    pool = HostPool(max_concurrency=12, per_host=2, interval=0.5)
    done = 0

    async def one(row: dict) -> dict:
        nonlocal done
        host = urlsplit(row["url"]).hostname or ""
        try:

            async def get():
                async with pool.slot(host):
                    return await client.get(row["url"])

            r = await retrying(get, attempts=4)
            html = r.text()
            ct = r.header("content-type")
            md = await asyncio.to_thread(to_markdown, html, ct, r.url)
            out = {**row, "status": r.status, "final_url": r.url, "content_type": ct,
                   "html": html, "markdown": md}  # fmt: skip
        except ChromintError as exc:
            out = {**row, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        done += 1
        if done % 50 == 0:
            print(f"{done}/{len(rows)}", flush=True)
        return out

    results = list(kept.values()) + list(await asyncio.gather(*(one(r) for r in rows)))
    with gzip.open(out_path, "wt") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")
    ok = [r for r in results if "error" not in r]
    print(f"{len(ok)} responses, {len(results) - len(ok)} connection errors")
    statuses: dict[int, int] = {}
    for r in ok:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    print("statuses:", dict(sorted(statuses.items())))


if __name__ == "__main__":
    asyncio.run(main())
