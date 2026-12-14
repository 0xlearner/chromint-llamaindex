import asyncio
import time

import pytest

from chromint_llamaindex.config import Settings
from chromint_llamaindex.judge import Judge, Verdict
from chromint_llamaindex.ladder import Attempt, Fetched, FetchLadder, _pass_guest_gate
from chromint_llamaindex.pool import HostPool, retrying


class Gauge:
    """Counts requests in flight, overall and per host."""

    def __init__(self):
        self.now, self.peak, self.per_host, self.peak_host, self.starts = 0, 0, {}, {}, {}

    async def run(self, host, seconds=0.05):
        self.starts.setdefault(host, []).append(time.monotonic())
        self.now += 1
        self.per_host[host] = self.per_host.get(host, 0) + 1
        self.peak = max(self.peak, self.now)
        self.peak_host[host] = max(self.peak_host.get(host, 0), self.per_host[host])
        await asyncio.sleep(seconds)
        self.now -= 1
        self.per_host[host] -= 1


async def test_caps_and_spacing():
    pool = HostPool(max_concurrency=3, per_host=2, interval=0.02, rand=lambda a, b: b)
    gauge = Gauge()

    async def req(host):
        async with pool.slot(host):
            await gauge.run(host)

    await asyncio.gather(*(req(h) for h in ["a"] * 6 + ["b"] * 6 + ["c"] * 6))
    assert gauge.peak == 3
    assert all(v <= 2 for v in gauge.peak_host.values())
    for starts in gauge.starts.values():  # 0.02 × 1.5 apart at least
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        assert min(gaps) >= 0.028


async def test_jitter_and_backoff():
    draws = iter([0.5, 1.5, 1.0, 2.0])
    pool = HostPool(interval=1.0, rand=lambda a, b: next(draws), clock=lambda: 100.0)
    await pool._pace("h")  # starts now; next start = 100 + 1.0 × 0.5
    assert pool._next_start["h"] == 100.5
    pool.backoff("h", seconds=10.0)  # 100 + 10 × 1.5
    assert pool._next_start["h"] == 115.0


class FakeResponse:
    def __init__(self, status, body):
        self.status, self._body, self.url = status, body, "https://shop.test/x"

    def text(self):
        return self._body

    def header(self, name):
        return "text/html"


WALL = "<html><body><h1>Access denied</h1></body></html>"
PAGE = "<html><body>" + "<p>Real product text here.</p>" * 200 + "</body></html>"


class FakeClient:
    def __init__(self, gauge):
        self.gauge = gauge

    async def get(self, url):
        await self.gauge.run("shop.test")
        return FakeResponse(403, WALL)


class FakeReplay:
    async def get(self, url):
        return FakeResponse(200, PAGE)


async def test_ladder_host_cap_and_single_flight_mint(tmp_path):
    settings = Settings(judge_mode="heuristic", codiv_api_key=None, sessions_dir=tmp_path)
    settings.per_host, settings.host_interval = 2, 0.0
    ladder = FetchLadder(settings, Judge(settings))
    gauge = Gauge()
    ladder._client = FakeClient(gauge)
    mints = []

    async def fake_browser(url, host, attempts, until=None, wait=0.0):
        mints.append(url)
        await asyncio.sleep(0.1)
        (tmp_path / f"{host}.json").write_text("{}")  # the saved session
        v = Verdict(True, "content", None, "heuristic")
        attempts.append(Attempt("browser", 0.1, 200, v))
        return Fetched(url, url, 200, PAGE, "text", "text/html", "browser", v, attempts)

    ladder._via_browser = fake_browser
    ladder._replay = lambda host: FakeReplay()
    urls = [f"https://shop.test/p/{i}" for i in range(6)]
    results = await asyncio.gather(*(ladder.fetch(u) for u in urls))

    assert gauge.peak_host["shop.test"] <= 2  # HTTP requests, per-host cap
    assert len(mints) == 1  # the others waited for that mint and replayed it
    tiers = sorted(r.tier for r in results)
    assert tiers == ["browser"] + ["replay"] * 5
    assert all(r.ok for r in results)
    await ladder.judge.aclose()


async def test_retrying_transient_only():
    calls = []

    async def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("client error (Connect): dns error: failed to lookup")
        return "ok"

    assert await retrying(flaky, base=0.001) == "ok" and len(calls) == 3

    async def broken():
        raise ValueError("not a connection problem")

    with pytest.raises(ValueError):
        await retrying(broken, base=0.001)


async def test_browser_tabs_run_in_parallel_one_per_site(tmp_path):
    settings = Settings(judge_mode="heuristic", codiv_api_key=None, sessions_dir=tmp_path)
    settings.host_interval, settings.browser_tabs = 0.0, 2
    ladder = FetchLadder(settings, Judge(settings))
    tabs = Gauge()

    async def fake_browser(url, host, attempts, until=None, wait=0.0):
        await tabs.run(host, seconds=0.05)
        v = Verdict(True, "content", None, "heuristic")
        return Fetched(url, url, 200, PAGE, "text", "text/html", "browser", v, attempts)

    ladder._via_browser = fake_browser
    urls = [f"https://{h}.test/p/{i}" for h in "abc" for i in range(2)]
    await asyncio.gather(*(ladder.render(u) for u in urls))
    assert tabs.peak == 2  # browser_tabs, across sites
    assert all(n == 1 for n in tabs.peak_host.values())  # one mint per site at a time
    await ladder.judge.aclose()



class FakeContext:
    def __init__(self, host):
        self.host, self.opened, self.closed = host, 0, False

    async def open(self, url):
        assert not self.closed
        self.opened += 1
        return url

    async def close(self):
        self.closed = True


class FakeMinter:
    def __init__(self):
        self.contexts = []

    async def new_context(self, site=None):
        self.contexts.append(FakeContext(site))
        return self.contexts[-1]


async def test_a_context_per_site_fresh_after_a_dropped_session(tmp_path):
    settings = Settings(judge_mode="heuristic", codiv_api_key=None, sessions_dir=tmp_path)
    ladder = FetchLadder(settings, Judge(settings))
    ladder._minter = FakeMinter()

    async def visit(host):
        async with ladder._mint_locks.setdefault(host, asyncio.Lock()):
            return await (await ladder._context(host)).open(f"https://{host}/")

    for host in ["a.test", "b.test", "a.test"]:
        await visit(host)
    first_a, b = ladder._minter.contexts
    assert first_a.opened == 2 and b.opened == 1  # a site keeps its context

    ladder._drop_session("a.test")  # flagged: its cookies go too
    assert not first_a.closed  # not while a tab of it may be open
    await visit("a.test")
    assert first_a.closed and len(ladder._minter.contexts) == 3
    assert not b.closed and ladder._minter.contexts[2].opened == 1
    # Each context shows its host's own persona, the fresh one included.
    assert [c.host for c in ladder._minter.contexts] == ["a.test", "b.test", "a.test"]
    await ladder.judge.aclose()

async def test_browser_reserve_kept_for_render(tmp_path):
    settings = Settings(judge_mode="heuristic", codiv_api_key=None, sessions_dir=tmp_path)
    settings.host_interval = 0.0
    ladder = FetchLadder(settings, Judge(settings))
    ladder._client = FakeClient(Gauge())
    browsed = []

    async def fake_browser(url, host, attempts, until=None, wait=0.0):
        browsed.append(url)
        v = Verdict(True, "content", None, "heuristic")
        attempts.append(Attempt("browser", 0.1, 200, v))
        return Fetched(url, url, 200, PAGE, "text", "text/html", "browser", v, attempts)

    ladder._via_browser = fake_browser
    ladder.browser_budget, ladder.browser_reserve = 1, 1
    walled = await ladder.fetch("https://shop.test/walled")  # may not take the reserved visit
    assert not walled.ok and browsed == [] and "budget" in walled.attempts[-1].error
    rendered = await ladder.render("https://shop.test/js-price")  # may
    assert rendered.ok and browsed == ["https://shop.test/js-price"] and ladder.browser_budget == 0
    await ladder.judge.aclose()


async def test_guest_gate():
    class Page:
        def __init__(self, text):
            self._text, self._url, self.clicked, self.went = text, "https://shop.test/?next=%2Fp%2F1", [], []

        async def text(self):
            return self._text

        async def click_by_text(self, t):
            self.clicked.append(t)

        async def wait_for_network_idle(self, **kw):
            pass

        async def url(self):
            return self._url

        async def goto(self, u):
            self.went.append(u)
            self._url = u

    gate = Page("Same-Day requires a membership. Sign in via Shop.test  Browse as a guest")
    assert await _pass_guest_gate(gate, "https://shop.test/p/1")
    assert gate.clicked == ["Browse as a guest"] and gate.went == ["https://shop.test/p/1"]
    plain = Page("Acme X200 Blender $64.99 Add to cart. Sign in for offers")
    assert not await _pass_guest_gate(plain, "https://shop.test/p/1") and plain.clicked == []


async def test_render_checks_learn_per_template(tmp_path):
    settings = Settings(judge_mode="heuristic", codiv_api_key=None, sessions_dir=tmp_path,
                        render_check="suspect", render_memory_dir=tmp_path / "mem")
    ladder = FetchLadder(settings, Judge(settings))
    header = "Scores | Fixtures | Tables | Sign in | " * 3
    table = " ".join(f"club{i} played {i} won {i % 7} drew {i % 3} points {i * 2}" for i in range(60))
    browsed = []

    def http(url, partial):
        v = Verdict(True, "content", None, "heuristic", partial=partial)
        return Fetched(url, url, 200, PAGE, header, "text/html", "http", v, [Attempt("http", 0.1, 200, v)])

    async def fake_browse(url, host, attempts, last, until=None, wait=0.0, reserve=0):
        browsed.append(url)
        v = Verdict(True, "content", None, "heuristic")
        return Fetched(url, url, 200, PAGE, header + table, "text/html", "browser", v,
                       [Attempt("browser", 2.0, 200, v)])

    ladder._browse = fake_browse
    # a new template that doesn't look partly rendered: not checked
    f = await ladder._fill("https://s.test/league/one", "s.test", http("https://s.test/league/one", False))
    assert f.tier == "http" and f.completeness is None and not browsed
    # it looks partly rendered: checked, and the browser had the table
    f = await ladder._fill("https://s.test/league/one", "s.test", http("https://s.test/league/one", True))
    assert f.tier == "browser" and f.completeness == "checked"
    assert [a.tier for a in f.attempts] == ["http", "browser"]
    # another page of the template goes to the browser without looking suspect
    f = await ladder._fill("https://s.test/league/two", "s.test", http("https://s.test/league/two", False))
    assert f.tier == "browser" and len(browsed) == 2
    settings.render_check = "off"
    plain = http("https://s.test/league/three", False)
    assert (await ladder._fill("https://s.test/league/three", "s.test", plain)) is plain and len(browsed) == 2
    # a caller that suspects something is missing forces the check, and it's learned
    f = await ladder._fill("https://s.test/cup/final", "s.test", http("https://s.test/cup/final", False), True)
    assert f.tier == "browser" and f.completeness == "checked" and len(browsed) == 3
    assert ladder.memory.get("https://s.test/cup/semi") is not None
    await ladder.judge.aclose()
