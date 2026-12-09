from llama_index.core.schema import Document

from chromint_llamaindex.tools import ToolLog, make_tools, shorten_links


def test_shorten_links():
    long = "https://www.walmart.com/sp/track?bt=1&" + "x" * 200
    assert shorten_links(f"[ad]({long})") == "[ad](https://www.walmart.com/sp/track)"
    assert shorten_links("[a](https://example.com/p)") == "[a](https://example.com/p)"


class FakeReader:
    def __init__(self):
        self.urls = []

    async def aload_data(self, url):
        self.urls.append(url)
        return [Document(id_=url, text="x" * 20_000,
                         metadata={"url": url, "fetched_via": "http", "seconds": 1.0})]  # fmt: skip


async def test_tools_route_and_cap():
    reader, log = FakeReader(), ToolLog()
    tools = {t.metadata.name: t for t in make_tools(reader, log)}
    assert set(tools) == {"compare_product", "web_search", "read_url", "amazon_product"}
    out = await tools["amazon_product"].acall(url_or_asin="B09XS7JWHH")
    assert reader.urls[-1] == "https://www.amazon.com/dp/B09XS7JWHH"
    assert "[... cut at 8000 of 20000 characters]" in out.content
    await tools["web_search"].acall(query="sony wh-1000xm5 price")
    assert reader.urls[-1] == "https://search.brave.com/search?q=sony+wh-1000xm5+price"
    await tools["read_url"].acall(url="https://example.com/a")
    assert len(log.docs) == 3
