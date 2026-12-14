"""Cheaper ways to render a page, against the ladder's Chrome.

Variants, each its own chromint minter (as the ladder launches it):
  chrome    Google Chrome, windowed under its own Xvfb (the ladder today)
  blocked   the same, with images, web fonts and autoplaying media off
            (Chrome switches; chromint has no request blocking)
  shell     chrome-headless-shell (Chrome for Testing) at the installed
            Chrome's major version, with the windowed Chrome's User-Agent

    python eval/renderers.py identity --shell PATH   # what a site can see
    python eval/renderers.py content --shell PATH    # text, time, memory

`content` visits the pages of eval/waits.py (hydration shells and a sample
of complete pages) with each variant, the same way: open, network quiet
(cap 6 s),
one scroll, then until the text stops growing for 2 s (cap 10 s), as
the ladder reads a page. The
text is compared with the chrome variant's by five-word runs.

Data: eval/data/renderers.jsonl.gz (not committed: third-party text).
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).parent))

from chromint import ChromintError  # noqa: E402
from chromint.http import Client  # noqa: E402
from chromint.mint import Minter  # noqa: E402

from chromint_llamaindex.config import Settings  # noqa: E402
from chromint_llamaindex.display import VirtualDisplay, chrome_env, headless_user_agent  # noqa: E402
from chromint_llamaindex.ladder import _await_still, _settle  # noqa: E402
from chromint_llamaindex.rendermemory import coverage  # noqa: E402
from hydration import DATA  # noqa: E402
from waits import pages  # noqa: E402

OUT = DATA / "renderers.jsonl.gz"
BLOCK = ["--blink-settings=imagesEnabled=false", "--disable-remote-fonts",
         "--autoplay-policy=user-gesture-required"]


class Variant:
    def __init__(self, name: str, shell: str | None) -> None:
        self.name, self.shell = name, shell
        self.minter: Minter | None = None
        self.display: VirtualDisplay | None = None

    async def start(self) -> None:
        marker = f"--probe-variant={self.name}"  # finds the process tree
        if self.name == "shell":
            ua = headless_user_agent()
            opts = {"chrome_path": self.shell, "headless": True,
                    "extra_args": [marker, f"--user-agent={ua}"]}
            self.minter = await Minter.launch(vendors=[], settle=3.0, **opts)
            return
        self.display = await asyncio.to_thread(VirtualDisplay)
        args = [marker] + (BLOCK if self.name == "blocked" else [])
        with chrome_env(self.display.name):
            self.minter = await Minter.launch(vendors=[], settle=3.0, extra_args=args)

    async def close(self) -> None:
        if self.minter:
            await self.minter.close()
        if self.display:
            self.display.close()

    def pss_mb(self) -> float:
        """Proportional memory of this variant's browser processes."""
        total = 0
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    cmd = f.read()
                if f"--probe-variant={self.name}".encode() not in cmd and not self._child(pid):
                    continue
                with open(f"/proc/{pid}/smaps_rollup") as f:
                    for line in f:
                        if line.startswith("Pss:"):
                            total += int(line.split()[1])
            except OSError:
                continue
        return total / 1024

    def _child(self, pid: str) -> bool:
        """Chrome's helper processes don't all repeat the launch flags; walk
        up to the variant's root."""
        try:
            for _ in range(6):
                with open(f"/proc/{pid}/stat") as f:
                    pid = f.read().rsplit(")", 1)[1].split()[1]
                if pid in ("0", "1"):
                    return False
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    if f"--probe-variant={self.name}".encode() in f.read():
                        return True
        except OSError:
            return False
        return False


async def read_page(minter: Minter, url: str) -> dict:
    t0 = time.monotonic()
    context = await minter.new_context()
    try:
        run = await context.open(url)
        page = run.page
        await _settle(page, timeout_ms=6_000)  # the ladder's read (ladder._via_browser)
        await _await_still(page)
        text = await page.text()
        seconds = time.monotonic() - t0
        session_ok = True
        try:
            await run.finish(urlsplit(url).hostname or "")
        except ChromintError as exc:
            session_ok = f"{type(exc).__name__}: {str(exc)[:120]}"
        return {"seconds": round(seconds, 2), "text": text, "session": session_ok}
    finally:
        await context.close()


# ---- identity ---------------------------------------------------------------

PROPS = """JSON.stringify({
  ua: navigator.userAgent, webdriver: navigator.webdriver,
  brands: navigator.userAgentData && navigator.userAgentData.brands,
  platform: navigator.platform, languages: navigator.languages,
  plugins: navigator.plugins.length, mimeTypes: navigator.mimeTypes.length,
  hw: navigator.hardwareConcurrency, mem: navigator.deviceMemory,
  screen: [screen.width, screen.height, screen.colorDepth, outerWidth, outerHeight, innerWidth, innerHeight],
  chrome: typeof window.chrome, chromeRuntime: !!(window.chrome && window.chrome.runtime),
  notification: typeof Notification !== 'undefined' && Notification.permission,
  webgl: (() => { try { const g = document.createElement('canvas').getContext('webgl');
    const d = g.getExtension('WEBGL_debug_renderer_info');
    return [g.getParameter(d.UNMASKED_VENDOR_WEBGL), g.getParameter(d.UNMASKED_RENDERER_WEBGL)]; }
    catch (e) { return String(e); } })(),
  fonts: document.fonts ? document.fonts.size : null,
})"""


async def identity(shell: str) -> None:
    peet = "https://tls.peet.ws/api/all"
    keys = ("ja4", "ja3_hash", "peetprint_hash", "akamai_fingerprint_hash")
    results = {}
    client = Client(chrome="latest", os=Settings().os, timeout=20)
    r = await client.get(peet)
    results["chromint http"] = {"net": json.loads(r.text())}
    for name in ("chrome", "blocked", "shell"):
        v = Variant(name, shell)
        await v.start()
        try:
            ctx = await v.minter.new_context()
            run = await ctx.open(peet)
            net = json.loads(await run.page.evaluate("document.body.innerText"))
            await run.page.goto("https://example.com/")
            await _settle(run.page)
            props = json.loads(await run.page.evaluate(PROPS))
            # did the image switch hold? a real image's natural width
            img = await run.page.evaluate(
                "new Promise(r => { const i = new Image(); i.onload = () => r(i.naturalWidth);"
                " i.onerror = () => r('error'); i.src = 'https://www.google.com/images/branding/"
                "googlelogo/1x/googlelogo_color_272x92dp.png'; setTimeout(() => r('timeout'), 5000); })")
            session = "ok"
            try:
                await run.finish("example.com")
            except ChromintError as exc:
                session = f"{type(exc).__name__}: {str(exc)[:150]}"
            results[name] = {"net": net, "props": props, "image": img, "session": session}
            await ctx.close()
        finally:
            await v.close()

    def net_summary(net: dict) -> dict:
        tls, h2 = net.get("tls", {}), net.get("http2", {})
        headers = []
        for frame in h2.get("sent_frames", []):
            if frame.get("frame_type") == "HEADERS":
                headers = [h.split(":", 2)[1] if h.startswith(":") else h.split(":", 1)[0]
                           for h in frame.get("headers", [])]
        return {"ja4": tls.get("ja4"), "ja3_hash": tls.get("ja3_hash"),
                "peetprint_hash": tls.get("peetprint_hash"),
                "akamai_fingerprint_hash": h2.get("akamai_fingerprint_hash"),
                "http_version": net.get("http_version"), "user_agent": net.get("user_agent"),
                "header_order": headers}

    base = net_summary(results["chrome"]["net"])
    print("== network (tls.peet.ws), compared with the windowed Chrome ==")
    for name, r in results.items():
        s = net_summary(r["net"])
        diff = {k: v for k, v in s.items() if v != base[k]}
        print(f"{name:14} {'same' if not diff else 'differs: ' + json.dumps(diff)[:600]}")
    print(f"\nchrome: ja4 {base['ja4']}  akamai {base['akamai_fingerprint_hash']}  {base['http_version']}")
    print("\n== what scripts see, compared with the windowed Chrome ==")
    bp = results["chrome"]["props"]
    for name in ("chrome", "blocked", "shell"):
        p = results[name]["props"]
        diff = {k: (bp.get(k), v) for k, v in p.items() if v != bp.get(k)}
        print(f"{name:8} image load: {results[name]['image']!s:8} session: {results[name]['session']}")
        print(f"         {'same' if not diff else json.dumps(diff)[:900]}")
    print("\nchrome props:", json.dumps(bp)[:900])
    (DATA / "renderers_identity.json").write_text(json.dumps(results, indent=1))


# ---- content ----------------------------------------------------------------


def read_rows() -> dict[tuple[str, str], dict]:
    out = {}
    if OUT.exists():
        try:
            with gzip.open(OUT, "rt") as f:
                for line in f:
                    r = json.loads(line)
                    out[(r["url"], r["variant"])] = r
        except (EOFError, OSError, json.JSONDecodeError):
            pass
    return out


async def content(shell: str) -> None:
    have = read_rows()
    todo = pages()
    variants = {n: Variant(n, shell) for n in ("chrome", "blocked", "shell")}
    for v in variants.values():
        await v.start()
    memory: dict[str, list[float]] = {n: [] for n in variants}
    gates = {n: asyncio.Semaphore(Settings().browser_tabs) for n in variants}
    done = 0

    async def sample_memory() -> None:
        while True:
            for n, v in variants.items():
                memory[n].append(await asyncio.to_thread(v.pss_mb))
            await asyncio.sleep(5)

    async def one(url: str, label: str, name: str) -> None:
        nonlocal done
        if (url, name) in have:
            return
        async with gates[name]:
            try:
                got = await asyncio.wait_for(read_page(variants[name].minter, url), timeout=90)
            except (ChromintError, asyncio.TimeoutError) as exc:
                got = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        with gzip.open(OUT, "at") as f:
            f.write(json.dumps({"url": url, "label": label, "variant": name, **got}) + "\n")
        done += 1
        if done % 30 == 0:
            print(f"{done}/{3 * len(todo)}", flush=True)

    sampler = asyncio.create_task(sample_memory())
    try:
        # each URL in the three variants close together in time
        await asyncio.gather(*(one(u, lab, n) for u, lab in todo for n in variants))
    finally:
        sampler.cancel()
        for v in variants.values():
            await v.close()
    mem = {n: (statistics.median(m) if m else None, max(m) if m else None) for n, m in memory.items()}
    (DATA / "renderers_memory.json").write_text(json.dumps(mem))
    report()


def report() -> None:
    rows = read_rows()
    mem_path = DATA / "renderers_memory.json"
    mem = json.loads(mem_path.read_text()) if mem_path.exists() else {}
    urls = sorted({u for u, _ in rows})
    print(f"{len(urls)} pages")
    for label in ("shell", "complete", None):
        print(f"\n== {label or 'all'} pages ==")
        print(f"{'variant':8} {'failed':>6} {'median s':>8} {'p90 s':>6} {'share of chrome text':>21} "
              f"{'≥ 90%':>6} {'session refused':>15}")
        for name in ("chrome", "blocked", "shell"):
            secs, shares, failed, refused, n = [], [], 0, 0, 0
            for u in urls:
                r, base = rows.get((u, name)), rows.get((u, "chrome"))
                if r is None or (label and r["label"] != label):
                    continue
                n += 1
                if "error" in r:
                    failed += 1
                    continue
                secs.append(r["seconds"])
                refused += r["session"] is not True
                if base and "error" not in base:
                    total, novel = coverage(r["text"], base["text"])
                    shares.append(1 - novel / total if total else 1.0)
            secs.sort()
            if not secs:
                continue
            print(f"{name:8} {failed:6} {statistics.median(secs):8.1f} {secs[int(0.9 * (len(secs) - 1))]:6.1f} "
                  f"{statistics.mean(shares):21.2f} {sum(s >= 0.9 for s in shares):3}/{len(shares):<3}"
                  f"{refused:15}")
    if mem:
        print("\nmemory (PSS of the browser's processes, 3 tabs busy): " + ", ".join(
            f"{n} median {m[0]:.0f} MB, peak {m[1]:.0f} MB" for n, m in mem.items() if m[0]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=("identity", "content", "report"))
    ap.add_argument("--shell", help="path to chrome-headless-shell")
    a = ap.parse_args()
    if a.step == "identity":
        asyncio.run(identity(a.shell))
    elif a.step == "content":
        asyncio.run(content(a.shell))
    else:
        report()
