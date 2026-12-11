"""Label every eval response with a third model, independent of both judges.

    python eval/label.py

DeepSeek V4 Pro gets a richer view than either judge (more text, the page's
end, the start of the body HTML) and a written rubric, and doesn't see which
probe produced the response. Its labels are proposals: eval/evaluate.py
exports the cases where it, the rules and the decider disagree (or where
it's unsure) for a human to confirm. Writes eval/data/labels.jsonl.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
from pathlib import Path

import httpx
from dotenv import load_dotenv
from lxml import html as lxml_html

from chromint_llamaindex.judge import PAGE_KINDS, Observed

DATA = Path(__file__).parent / "data"
MODEL = os.environ.get("LABEL_MODEL", "deepseek-v4-pro")

RUBRIC = """\
You label HTTP responses for a web-scraping evaluation: what would a person
see if they opened this URL? Pick exactly one label:

- content: the real page a visitor asked for (article, product, listing,
  search results, docs, a working homepage, a data/API response). Short is
  fine if it's real (e.g. a minimal site).
- captcha_or_challenge: a bot check, captcha, "verify you are human",
  "checking your browser", "press and hold", a JavaScript challenge page.
- access_denied: forbidden, blocked, "access denied", rate-limited ("too many
  requests"), geo-blocked, or a refusal with no challenge to solve.
- login_wall: the page is a sign-in/sign-up form or asks the visitor to log
  in before showing anything. A login form counts as login_wall even when
  the URL itself was /login.
- js_shell: an empty application shell whose content needs JavaScript
  (almost no visible text, mostly scripts, "enable JavaScript to continue"
  with no challenge).
- not_found: the requested page doesn't exist: a 404 page, a "page not found"
  served with status 200 (soft 404), or a redirect to the homepage or a
  generic page instead of the specific page requested.
- error: a server error or "something went wrong" page (5xx and similar).

Judge by what the page shows, using the status code as evidence, not as the
answer (a 200 can be a 404 page; a 403 can be a captcha). Answer as JSON:
{"label": "<one label>", "confidence": "high" | "medium" | "low",
 "why": "<one short sentence>"}
"""


def view(r: dict) -> str:
    o = Observed(r["status"], r["final_url"], r["html"], r["markdown"], r.get("content_type"))
    text = r["markdown"].strip()
    body = ""
    try:
        root = lxml_html.document_fromstring(r["html"]) if r["html"].strip() else None
        if root is not None:
            for junk in root.xpath("//script|//style|//svg|//noscript"):
                junk.drop_tree()
            node = root.find("body")
            body = lxml_html.tostring(node if node is not None else root, encoding="unicode")
    except Exception:
        pass
    scripts, forms = o.counts()
    body = re.sub(r"\s+", " ", body)[:1500]
    head = text[:6000]
    tail = f"\n[...]\n{text[-800:]}" if len(text) > 6800 else ""
    return (
        f"Requested URL: {r['url']}\nFinal URL: {r['final_url']}\nHTTP status: {r['status']}\n"
        f"Content-Type: {r.get('content_type')}\nTitle: {o.title() or '(none)'}\n"
        f"HTML: {len(r['html'])} chars, {scripts} scripts, {forms} forms; visible text: {len(text)} chars\n\n"
        f"Visible text:\n{head or '(none)'}{tail}\n\n"
        f"Body HTML (scripts/styles removed, start):\n{body}"
    )


async def label(client: httpx.AsyncClient, r: dict) -> dict:
    for attempt in range(4):
        try:
            resp = await client.post(
                "https://api.deepseek.com/chat/completions",
                json={
                    "model": MODEL,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": RUBRIC},
                        {"role": "user", "content": view(r)},
                    ],
                },
            )
            resp.raise_for_status()
            out = json.loads(resp.json()["choices"][0]["message"]["content"])
            if out.get("label") in PAGE_KINDS:
                return {"url": r["url"], **out}
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        await asyncio.sleep(2 * (attempt + 1))
    return {"url": r["url"], "label": None, "confidence": "low", "why": "labeling failed"}


async def main() -> None:
    load_dotenv()
    rows = [json.loads(line) for line in gzip.open(DATA / "responses.jsonl.gz", "rt")]
    rows = [r for r in rows if "error" not in r]
    out_path = DATA / "labels.jsonl"
    done = {json.loads(line)["url"] for line in out_path.open()} if out_path.exists() else set()
    todo = [r for r in rows if r["url"] not in done]
    print(f"{len(done)} labeled, {len(todo)} to label with {MODEL}")
    gate = asyncio.Semaphore(6)
    headers = {"Authorization": f"Bearer {os.environ['DEEPSEEK_API_KEY']}"}
    async with httpx.AsyncClient(headers=headers, timeout=120) as client:

        async def one(r: dict) -> None:
            async with gate:
                result = await label(client, r)
            with out_path.open("a") as f:
                f.write(json.dumps(result) + "\n")

        await asyncio.gather(*(one(r) for r in todo))
    labels = [json.loads(line) for line in out_path.open()]
    counts: dict[str, int] = {}
    for x in labels:
        counts[str(x["label"])] = counts.get(str(x["label"]), 0) + 1
    print(f"{len(labels)} labels: {counts}")


if __name__ == "__main__":
    asyncio.run(main())
