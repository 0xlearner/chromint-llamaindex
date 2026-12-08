import httpx
import pytest

from chromint_llamaindex.config import Settings
from chromint_llamaindex.judge import Judge, Observed, heuristic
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
        }})  # fmt: skip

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
    }  # fmt: skip
    assert browser_proxy(None) == {}
