import random

from chromint_llamaindex.rendermemory import (
    HTTP_OK,
    NEEDS_BROWSER,
    RenderMemory,
    classify,
    coverage,
    template_key,
)


def test_template_keys_group_pages_of_one_kind():
    assert template_key("https://finance.yahoo.com/quote/AAPL/") == template_key("https://finance.yahoo.com/quote/GPRO/")
    assert template_key("https://letterboxd.com/film/midsommar/") == "letterboxd.com/film/{}"
    assert template_key("https://www.nba.com/team/1610612755/sixers") == "nba.com/team/{}/{}"
    # lone sections are different pages, a lone item isn't
    assert template_key("https://www.nba.com/standings") != template_key("https://www.nba.com/teams")
    assert template_key("https://x.test/p-12345") == template_key("https://x.test/p-67890")
    # query keys count, values don't
    assert template_key("https://x.test/s?q=a&page=2") == template_key("https://x.test/s?page=9&q=b")
    assert template_key("https://x.test/s?q=a") != template_key("https://x.test/s?q=a&sort=new")


def test_classify_compares_the_two_views():
    shell = "Site header | Menu | Footer"
    table = " ".join(f"team{i} won {i} games lost {30 - i} games this season" for i in range(40))
    assert classify(shell, shell + "\n" + table) == NEEDS_BROWSER
    assert classify(shell + "\n" + table, table) == HTTP_OK
    # formatting differences don't count as missing content
    assert coverage("| a b | c d | e f g h |", "a b c d e f g h")[1] == 0
    assert classify("x", "tiny page") is None  # nothing to learn from


def test_memory_learns_rechecks_and_flips(tmp_path):
    mem = RenderMemory(tmp_path, random.Random(0))
    url = "https://scores.test/league/premier"
    assert mem.should_check(url, suspect=False, mode="new")
    assert not mem.should_check(url, suspect=False, mode="suspect")
    assert mem.should_check(url, suspect=True, mode="suspect")

    mem.record(url, NEEDS_BROWSER)
    # a sibling page of the template goes to the browser from now on
    assert mem.should_check("https://scores.test/league/laliga", suspect=False, mode="suspect")

    other = "https://shop.test/p/123-blue-shirt"
    for _ in range(6):
        mem.record(other, HTTP_OK)
    entry = mem.get("https://shop.test/p/456-red-shirt")
    assert entry.verdict == HTTP_OK and entry.agree == 6 and entry.recheck() < 0.1
    checks = sum(mem.should_check("https://shop.test/p/9-x-y", False, "new") for _ in range(1000))
    assert 40 < checks < 140  # a falling sample, not every page

    mem.record(other, NEEDS_BROWSER)  # the site changed
    entry = mem.get(other)
    assert (entry.verdict, entry.flips, entry.agree) == (NEEDS_BROWSER, 1, 1)
    # persisted per host
    assert RenderMemory(tmp_path).get(other).verdict == NEEDS_BROWSER


def test_host_mode_follows_the_site(tmp_path):
    mem = RenderMemory(tmp_path, random.Random(0))
    assert mem.should_check("https://news.test/a/1", False, "host")  # host unseen: check
    mem.record("https://news.test/a/1", HTTP_OK)
    assert not mem.should_check("https://news.test/topics/x", False, "host")  # site serves HTML
    assert mem.should_check("https://news.test/topics/x", True, "host")  # unless it looks partial
    mem.record("https://news.test/live/1", NEEDS_BROWSER)
    assert mem.should_check("https://news.test/scores/x", False, "host")  # site has JS pages
