import httpx
import pytest

from chromint_llamaindex.config import Settings
from chromint_llamaindex.judge import Judge, Observed, fallback, heuristic, state
from chromint_llamaindex.ladder import browser_proxy

ARTICLE = "<html><head><title>Headphones</title></head><body>" + "<p>Real words.</p>" * 400 + "</body></html>"
WALL = (
    "<html><head><title>Amazon.com</title></head><body><p>Click the button below to continue "
    "shopping</p><form action='/errors_page/validateCaptcha'><button>Continue shopping</button>"
    "</form></body></html>"
)


def obs(status=200, html=ARTICLE, markdown=None):
    return Observed(status, "https://example.test/x", html, markdown if markdown is not None else "word " * 600)


def test_heuristics_settle_clear_cases():
    assert heuristic(obs(404)).page_kind == "not_found"
    assert heuristic(obs(403)).page_kind == "access_denied"
    assert heuristic(obs(html=WALL, markdown="Click the button")).page_kind == "captcha_or_challenge"
    assert heuristic(obs()).ok
    # a script mentioning captcha doesn't make a long article a wall
    assert heuristic(obs(html=ARTICLE.replace("<head>", "<head><script>captchaConfig={}</script>"))).ok


def test_unclear_pages_go_to_the_decider():
    assert heuristic(obs(status=503, html="<html><body>Sorry</body></html>", markdown="Sorry")) is None
    assert heuristic(obs(html="<html><body><div id=root></div></body></html>", markdown="")) is None


def fake_decider(p_content, choice, probabilities=None):
    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read().decode()
        assert '"criteria"' in body and '"state"' in body
        return httpx.Response(200, json={"answers": {
            "is_content": {"type": "noul", "noul": p_content},
            "page_kind": {"type": "choice", "choice": choice, "confidence": 0.9,
                          "probabilities": probabilities or {choice: 0.9}},
        }})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_decider_verdicts():
    s = Settings(codiv_api_key="k", judge_mode="decider")
    v = await Judge(s, fake_decider(0.02, "login_wall")).assess(obs())
    assert (v.ok, v.page_kind, v.source, v.escalate) == (False, "login_wall", "decider", False)
    v = await Judge(s, fake_decider(0.97, "content")).assess(obs())
    assert v.ok and v.p_content == pytest.approx(0.97)
    # not content, yet the choice says content: the runner-up kind is used
    v = await Judge(s, fake_decider(0.1, "content", {"content": 0.5, "js_shell": 0.4, "error": 0.1})).assess(obs())
    assert (v.ok, v.page_kind, v.escalate) == (False, "js_shell", True)


async def test_decider_failure_falls_back_to_heuristics():
    broken = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(529)))
    s = Settings(codiv_api_key="k", judge_mode="auto")
    v = await Judge(s, broken).assess(obs(html="<html><body><div id=root></div></body></html>", markdown=""))
    assert (v.page_kind, v.source) == ("js_shell", "heuristic-fallback")


def test_browser_proxy_splits_credentials():
    assert browser_proxy("socks5://us%40r:p%3Ass@gw.example:12321") == {
        "proxy": "socks5://gw.example:12321", "proxy_username": "us@r", "proxy_password": "p:ss",
    }
    assert browser_proxy(None) == {}


NAV = " ".join(f"[Section {i}](https://example.test/s{i})" for i in range(150))


def test_link_heavy_or_short_pages_go_to_the_decider():
    # a homepage of navigation links: long markdown, little prose
    assert heuristic(obs(markdown=NAV + " Welcome to our site.")) is None
    assert heuristic(obs(markdown="word " * 150)) is None


def test_password_field_on_a_short_page_is_a_login_wall():
    form = "<html><body><form><input type='password' name='pw'></form></body></html>"
    assert heuristic(obs(html=form, markdown="Sign in to continue")).page_kind == "login_wall"
    # a long page with a sign-in box in its header is still content
    assert heuristic(obs(html=ARTICLE.replace("<body>", "<body><input type=password>"))).ok


def moved(requested, final):
    return Observed(200, final, ARTICLE, "word " * 600, requested=requested)


def test_redirects_that_may_be_soft_404s():
    assert moved("https://example.test/a/b", "https://example.test/").moved() == "root"
    assert moved("https://example.test/a/b", "https://example.test/en/").moved() == "root"
    assert moved("https://example.test/a/b", "https://example.test/a").moved() == "up"
    assert moved("https://markets.example.test/", "https://example.test/markets").moved() == "up"
    assert moved("https://example.test/login", "https://example.test/about-us").moved() == "away"
    # slug fixes, trailing slashes, www and locale prefixes are the same page
    assert moved("https://example.test/a/best-2026", "https://www.example.test/a/best-2026-guide/").moved() is None
    assert moved("https://example.test/a/b", "https://example.test/en-us/a/b").moved() is None
    assert moved("https://example.test/", "https://example.test/home/").moved() is None
    # any move skips the fast accept; only a move to the homepage is a verdict on its own
    assert heuristic(moved("https://example.test/login", "https://example.test/about-us")) is None
    assert fallback(moved("https://example.test/x", "https://example.test/")).page_kind == "not_found"
    assert fallback(moved("https://example.test/w/shoes", "https://example.test/w/")).ok


def test_decider_sees_the_requested_url():
    shown = state(moved("https://example.test/login", "https://example.test/"))
    assert "Requested URL: https://example.test/login" in shown
    assert "Requested URL" not in state(obs())


def test_partly_rendered_content_is_flagged_not_refused():
    from chromint_llamaindex.judge import mark_partial

    state = "<script id='__NEXT_DATA__' type='application/json'>" + '{"row": 1}' * 5_000 + "</script>"
    shell = obs(html=ARTICLE.replace("</body>", state + "</body>"), markdown="word " * 250)
    v = mark_partial(shell, heuristic(shell) or fallback(shell))
    assert v.ok and v.partial and "app state data" in v.reason
    commented = obs(html=ARTICLE.replace("</body>", "<!-- <table><tr><td>1</td></tr></table> --></body>"))
    assert mark_partial(commented, heuristic(commented)).partial
    skeletons = obs(html=ARTICLE.replace("<body>", "<body>" + "<div class='card-skeleton'></div>" * 12))
    assert mark_partial(skeletons, heuristic(skeletons)).partial
    plain = obs()
    assert not mark_partial(plain, heuristic(plain)).partial
    # a refusal stays a refusal, never "partial"
    assert not mark_partial(shell, heuristic(obs(403))).partial
