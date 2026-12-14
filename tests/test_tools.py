from llama_index.core.schema import Document

from chromint_llamaindex.tools import PARTIAL, UNCHECKED, ToolLog, completeness_note, make_tools, shorten_links


def test_shorten_links():
    long = "https://www.walmart.com/sp/track?bt=1&" + "x" * 200
    assert shorten_links(f"[ad]({long})") == "[ad](https://www.walmart.com/sp/track)"
    assert shorten_links("[a](https://example.com/p)") == "[a](https://example.com/p)"


class FakeReader:
    def __init__(self):
        self.urls = []

    async def aload_data(self, url, render=False):
        self.urls.append((url, True) if render else url)
        via, completeness = ("browser", "checked") if render else ("http", "unchecked")
        return [Document(id_=url, text="x" * 20_000,
                         metadata={"url": url, "fetched_via": via, "seconds": 1.0,
                                   "completeness": completeness})]


async def test_tools_route_and_cap():
    reader, log = FakeReader(), ToolLog()
    tools = {t.metadata.name: t for t in make_tools(reader, log)}
    assert set(tools) == {"compare_product", "web_search", "read_url", "amazon_product"}
    out = await tools["amazon_product"].acall(url_or_asin="B09XS7JWHH")
    assert reader.urls[-1] == "https://www.amazon.com/dp/B09XS7JWHH"
    assert "[... cut at 8000 of 20000 characters]" in out.content
    named = await tools["amazon_product"].acall(url_or_asin="Sony WH-1000XM5")
    assert "not an ASIN" in named.content and len(reader.urls) == 1  # nothing fetched
    await tools["web_search"].acall(query="sony wh-1000xm5 price")
    assert reader.urls[-1] == "https://search.brave.com/search?q=sony+wh-1000xm5+price"
    out = await tools["read_url"].acall(url="https://example.com/a")
    assert len(log.docs) == 3 and out.content.endswith(UNCHECKED)
    out = await tools["read_url"].acall(url="https://example.com/a", render=True)
    assert reader.urls[-1] == ("https://example.com/a", True) and "render=True" not in out.content


def test_completeness_note():
    page = {"fetched_via": "http", "blocked": False}
    assert completeness_note({**page, "completeness": "unchecked"}) == UNCHECKED
    assert completeness_note({**page, "completeness": "unchecked", "partial": True}) == PARTIAL
    assert completeness_note({**page, "completeness": "checked"}) is None
    assert completeness_note({**page, "completeness": "remembered"}) is None
    assert completeness_note({**page, "completeness": "unchecked", "parser": "recipe:shop.test"}) is None
    assert completeness_note({"fetched_via": "browser", "completeness": "rendered"}) is None
    assert completeness_note({"fetched_via": "blocked", "blocked": True}) is None


def test_scenarios_build_agents_on_the_same_tools():
    from datetime import date

    from llama_index.core.llms import MockLLM

    from chromint_llamaindex.scenarios import EVIDENCE, SCENARIOS, scenario_agent

    assert set(SCENARIOS) == {"procurement", "competitor_watch", "voice_of_customer", "marketplace"}
    for name, s in SCENARIOS.items():
        agent = scenario_agent(name, FakeReader(), llm=MockLLM())
        assert {t.metadata.name for t in agent.tools} == {"compare_product", "web_search", "read_url",
                                                           "amazon_product"}
        assert agent.system_prompt.endswith(EVIDENCE) and "{today}" not in agent.system_prompt
        assert s.questions, name
    assert date.today().isoformat() in scenario_agent("competitor_watch", FakeReader(), llm=MockLLM()).system_prompt
