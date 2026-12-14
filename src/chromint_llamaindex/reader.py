"""A LlamaIndex reader on the fetch ladder.

    async with ChromintWebReader() as reader:
        docs = await reader.aload_data(["https://www.amazon.com/dp/B09XS7JWHH"])

Each URL becomes one `Document`: the page as markdown, with metadata saying
how it was fetched (`fetched_via`: http, replay or browser), what the judge
made of it, and any product facts the page declares (JSON-LD). A page nothing
got past becomes a short `blocked` Document instead of an exception, so an
agent can read why and move on.
"""

from __future__ import annotations

import asyncio
import functools
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from llama_index.core.readers.base import BaseReader
from llama_index.core.schema import Document

from . import sites
from .config import Settings
from .judge import Observed
from .ladder import Fetched, FetchLadder
from .productpage import read_offline
from .recipes import Recipes
from .sites import brave

#: Bookkeeping an LLM or an embedding gains nothing from.
HIDDEN_KEYS = ["final_url", "status", "judge", "p_content", "trace", "fetched_at", "seconds"]


BLOCKED_AS = {
    "captcha_or_challenge": "a bot check",
    "access_denied": "an access-denied page",
    "login_wall": "a sign-in page",
    "js_shell": "an empty app shell",
    "not_found": "a not-found page",
    "error": "an error page",
}


@functools.cache
def _recipes() -> Recipes:
    """The approved recipes, loaded once."""
    return Recipes()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _document(url: str, text: str, metadata: dict[str, Any]) -> Document:
    return Document(
        id_=url,
        text=text,
        metadata={k: v for k, v in metadata.items() if v is not None},
        excluded_llm_metadata_keys=HIDDEN_KEYS,
        excluded_embed_metadata_keys=HIDDEN_KEYS,
    )


def to_document(f: Fetched) -> Document:
    v = f.verdict
    metadata: dict[str, Any] = {
        "url": f.url,
        "final_url": f.final_url,
        "title": Observed(f.status or 0, f.final_url, f.html, "").title() or None,
        "fetched_via": f.tier or "blocked",
        "blocked": not f.ok,
        "page_kind": v.page_kind if v else "error",
        "status": f.status,
        "judge": v.source if v else None,
        "p_content": round(v.p_content, 3) if v and v.p_content is not None else None,
        # Read over HTTP, but the HTML suggests a browser would show more.
        "partial": True if v and v.ok and v.partial and f.tier != "browser" else None,
        # "checked" (HTTP and browser compared), "remembered" (its template
        # was), "unchecked": how far the page is known to be complete.
        "completeness": (f.completeness or ("rendered" if f.tier == "browser" else "unchecked")) if f.ok else None,
        "trace": f.trace(),
        "seconds": round(sum(a.seconds for a in f.attempts), 1),
        "fetched_at": _now(),
    }
    if f.ok:
        parsed = sites.parse(f.final_url, f.html)
        if parsed is not None:  # a site parser keeps what a generic render loses
            text, facts = parsed
        else:
            product, recipe = read_offline(f.final_url, f.html, _recipes())
            text, facts = f.markdown, product.metadata() if product else {}
            if recipe is not None:
                facts["parser"] = f"recipe:{recipe.host}"
        metadata.update(facts)
    else:
        reason = v.reason if v else "no response"
        what = BLOCKED_AS.get(metadata["page_kind"], "something other than the page")
        text = f"Could not read {f.url}: got {what} ({reason}). Tried: {f.trace() or 'nothing'}."
    return _document(f.url, text, metadata)


class ChromintWebReader(BaseReader):
    """Web pages as Documents: chromint's HTTP client first, a browser mint
    when a System One judge says the page is in the way.

    Use it as an async context manager to keep the HTTP client, saved
    sessions and the Chrome between calls; `load_data` (sync) opens and
    closes everything per call.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        concurrency: int | None = None,
        include_blocked: bool = True,
        ladder: FetchLadder | None = None,
    ) -> None:
        self.settings = settings or Settings()
        if concurrency is not None:  # requests in flight overall; see HostPool
            self.settings.max_concurrency = concurrency
        self.include_blocked = include_blocked
        self._ladder = ladder
        self._brave: brave.BraveSearch | None = None

    async def __aenter__(self) -> ChromintWebReader:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._ladder is not None:
            await self._ladder.aclose()
            self._ladder = None

    def ladder(self) -> FetchLadder:
        if self._ladder is None:
            self._ladder = FetchLadder(self.settings)
        return self._ladder

    async def aload_data(self, urls: str | list[str], render: bool = False) -> list[Document]:  # type: ignore[override]
        """With `render`, every page is also rendered in the browser and the
        fuller of the two views kept (and the comparison remembered for its
        URL template): for pages you know or suspect are filled in by
        JavaScript."""
        urls = [urls] if isinstance(urls, str) else list(dict.fromkeys(urls))
        ladder = self.ladder()

        # All at once: the ladder's HostPool caps requests overall and per
        # host, and spaces each host's requests with jitter.
        async def one(url: str) -> Document:
            if brave.is_search_url(url):  # its data API: no browser needed
                async with ladder.pool.slot("search.brave.com"):
                    return await self._brave_document(url)
            return to_document(await ladder.fetch(url, check=render))

        docs = await asyncio.gather(*(one(u) for u in urls))
        return [d for d in docs if self.include_blocked or not d.metadata["blocked"]]

    async def _brave_document(self, url: str) -> Document:
        if self._brave is None:
            self._brave = brave.BraveSearch(proxy=self.settings.proxy, os=self.settings.os)
        start = time.monotonic()
        query = brave.query_of(url)
        metadata: dict[str, Any] = {"url": url, "title": f"Brave Search: {query}",
                                    "parser": "brave", "fetched_via": "http"}
        try:
            page = await self._brave.search(query)
        except brave.BraveBlocked as exc:
            metadata.update(blocked=True, page_kind="access_denied", trace=f"brave:{exc}")
            text = f"Could not search Brave for {query!r}: {exc}."
        else:
            stores = page.stores()
            metadata.update(
                blocked=False, page_kind="content", trace="brave:__data.json",
                search_query=query, search_country=page.country,
                result_count=len(page.results), store_count=len(stores),
            )
            if stores:
                cheapest = min(stores, key=lambda x: x.price or float("inf"))
                metadata.update(
                    # Flat, for filters: "Best Buy#1 $245.99; Sony#2 $198.00; ..."
                    store_ranking="; ".join(
                        f"{x.store}#{x.position} {x.price:.2f}" for x in stores
                    ),
                    top_store=stores[0].store, top_store_position=stores[0].position,
                    cheapest_store=cheapest.store, cheapest_store_price=cheapest.price,
                    cheapest_store_position=cheapest.position,
                )
            text = brave.to_markdown(page)
        metadata["seconds"] = round(time.monotonic() - start, 1)
        metadata["fetched_at"] = _now()
        if metadata["blocked"]:
            metadata["fetched_via"] = "blocked"
        return _document(url, text, metadata)

    def load_data(self, urls: str | list[str], render: bool = False) -> list[Document]:  # type: ignore[override]
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError("inside an event loop: use `await reader.aload_data(...)`")

        async def run() -> list[Document]:
            async with ChromintWebReader(self.settings, include_blocked=self.include_blocked) as reader:
                return await reader.aload_data(urls, render=render)

        return asyncio.run(run())

    def lazy_load_data(self, urls: str | list[str]) -> Iterable[Document]:  # type: ignore[override]
        yield from self.load_data(urls)
