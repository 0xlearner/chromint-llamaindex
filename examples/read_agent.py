"""A general research agent on web_search and read_url: does it ask for the
browser when a page says parts may be missing?

    python examples/read_agent.py "Who is top of the Premier League table right now?"

Prints each tool call (watch for read_url(..., render=True)), the answer,
and how each page was fetched. Goes direct by default (CHROMINT_USE_PROXY=1
for the proxy). RENDER_MEMORY_DIR picks the render memory; point it at an
empty folder to see the cold start.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from datetime import date

from llama_index.core.agent.workflow import FunctionAgent, ToolCall, ToolCallResult

from chromint_llamaindex.reader import ChromintWebReader
from chromint_llamaindex.tools import ToolLog, deepseek, fetch_trace, make_tools

DEFAULT = "Who is top of the Premier League table right now, and with how many points?"

PROMPT = f"""\
You answer questions from pages you read with your tools, never from memory.
Find a good source with web_search, read it with read_url, and answer with
the figures you read and the URL they came from. Today is {date.today().isoformat()}."""


async def main() -> None:
    question = " ".join(sys.argv[1:]) or DEFAULT
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    log = ToolLog()
    start = time.monotonic()
    async with ChromintWebReader() as reader:
        tools = [t for t in make_tools(reader, log) if t.metadata.name in ("web_search", "read_url")]
        agent = FunctionAgent(tools=tools, llm=deepseek(), system_prompt=PROMPT)
        handler = agent.run(user_msg=question)
        async for event in handler.stream_events():
            if isinstance(event, ToolCallResult):
                content = str(event.tool_output.content)
                note = "  [note: may be incomplete]" if content.rstrip().endswith("render=True).]") else ""
                print(f"  ← {content.split(chr(10), 1)[0]} {len(content.split())} words{note}", flush=True)
            elif isinstance(event, ToolCall):
                print(f"→ {event.tool_name}({json.dumps(event.tool_kwargs)})", flush=True)
        answer = await handler

    print("\n" + "=" * 78 + f"\n{question}\n" + "=" * 78)
    print(str(answer))
    print("\n--- how each page was fetched ---")
    print("\n".join(fetch_trace(log)))
    print(f"total {time.monotonic() - start:.0f}s")


if __name__ == "__main__":
    asyncio.run(main())
