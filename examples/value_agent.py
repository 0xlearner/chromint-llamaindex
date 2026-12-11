"""Ask the value agent about a product, and show how each page was fetched.

    python examples/value_agent.py "Is the Sony WH-1000XM5 good value right now?"

Goes direct by default. For US prices on Amazon (it hides prices outside its
delivery area), set CHROMINT_USE_PROXY=1 to use CHROMINT_PROXY.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time

from llama_index.core.agent.workflow import ToolCall, ToolCallResult

from chromint_llamaindex.reader import ChromintWebReader
from chromint_llamaindex.tools import ToolLog, fetch_trace, value_agent

DEFAULT = "Is the Sony WH-1000XM5 (Amazon ASIN B09XS7JWHH) good value right now?"


async def main() -> None:
    question = " ".join(sys.argv[1:]) or DEFAULT
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    log = ToolLog()
    start = time.monotonic()
    async with ChromintWebReader() as reader:
        agent = value_agent(reader, log=log)
        handler = agent.run(user_msg=question)
        async for event in handler.stream_events():
            if isinstance(event, ToolCall) and not isinstance(event, ToolCallResult):
                print(f"→ {event.tool_name}({json.dumps(event.tool_kwargs)})", flush=True)
            elif isinstance(event, ToolCallResult):
                head = str(event.tool_output.content).split("\n", 1)[0]
                print(f"  ← {head}", flush=True)
        answer = await handler

    print("\n" + "=" * 78 + f"\n{question}\n" + "=" * 78)
    print(str(answer))
    print("\n--- how each page was fetched ---")
    print("\n".join(fetch_trace(log)))
    print(f"total {time.monotonic() - start:.0f}s")


if __name__ == "__main__":
    asyncio.run(main())
