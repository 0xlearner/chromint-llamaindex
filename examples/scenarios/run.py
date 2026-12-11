"""Run one scenario agent end to end, and keep what it did.

    python examples/scenarios/run.py procurement            # its first question
    python examples/scenarios/run.py procurement 2          # its second question
    python examples/scenarios/run.py marketplace "Map the market for ..."
    python examples/scenarios/run.py voice_of_customer --save

Scenarios: procurement, competitor_watch, voice_of_customer, marketplace
(prompts in src/chromint_llamaindex/scenarios.py). Prints each tool call as
it happens, the answer, and how every page was fetched. --save also writes
that to examples/scenarios/<scenario>/runs/<date>-<question>.md.

Goes direct by default. For US prices on Amazon and US stores, set
CHROMINT_USE_PROXY=1 to use CHROMINT_PROXY (see .env.example).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import time
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from llama_index.core.agent.workflow import ToolCall, ToolCallResult

from chromint_llamaindex.reader import ChromintWebReader
from chromint_llamaindex.scenarios import SCENARIOS, scenario_agent
from chromint_llamaindex.tools import ToolLog, fetch_trace

HERE = Path(__file__).parent


async def run(name: str, question: str) -> dict:
    log = ToolLog()
    calls: list[str] = []
    start = time.monotonic()
    async with ChromintWebReader() as reader:
        agent = scenario_agent(name, reader, log=log)
        handler = agent.run(user_msg=question)
        async for event in handler.stream_events():
            if isinstance(event, ToolCall) and not isinstance(event, ToolCallResult):
                calls.append(f"{event.tool_name}({json.dumps(event.tool_kwargs)})")
                print(f"→ {calls[-1]}", flush=True)
            elif isinstance(event, ToolCallResult):
                print(f"  ← {str(event.tool_output.content).split(chr(10), 1)[0][:120]}", flush=True)
        answer = str(await handler)
        proxy = "US proxy" if reader.settings.proxy else "direct"
    tables = [d.text for d in log.docs if d.metadata["fetched_via"] == "compare"]
    return {"answer": answer, "calls": calls, "trace": fetch_trace(log), "tables": tables,
            "seconds": round(time.monotonic() - start), "network": proxy}


def transcript(name: str, question: str, got: dict) -> str:
    s = SCENARIOS[name]
    return "\n".join([
        f"# {s.title}: {date.today().isoformat()}", "",
        f"> {question}", "",
        f"Run: `python examples/scenarios/run.py {name} \"…\"`, {got['network']}, "
        f"{got['seconds']} s, {len(got['calls'])} tool calls.", "",
        "## Answer", "", got["answer"].strip(), "",
        "## Tool calls", "", *[f"{i}. `{c}`" for i, c in enumerate(got["calls"], 1)], "",
        "## How each page was fetched", "", "```", *got["trace"], "```", "",
        *(["## The comparisons behind the prices", "", *got["tables"], ""] if got["tables"] else []),
    ])


async def main() -> None:
    load_dotenv(".env")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("scenario", choices=sorted(SCENARIOS))
    ap.add_argument("question", nargs="?", default="1",
                    help="a question, or the number of one of the scenario's own (default 1)")
    ap.add_argument("--save", action="store_true", help="write the run to the scenario's runs/ folder")
    args = ap.parse_args()
    own = SCENARIOS[args.scenario].questions
    question = own[int(args.question) - 1] if args.question.isdigit() else args.question
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    got = await run(args.scenario, question)
    print("\n" + "=" * 78 + f"\n{question}\n" + "=" * 78)
    print(got["answer"])
    print("\n--- how each page was fetched ---\n" + "\n".join(got["trace"]))
    print(f"total {got['seconds']}s ({got['network']})")
    if args.save:
        slug = "-".join(re.findall(r"[a-z0-9]+", question.lower())[:8])
        out = HERE / args.scenario / "runs" / f"{date.today().isoformat()}-{slug}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(transcript(args.scenario, question, got))
        print(f"saved {out}")


if __name__ == "__main__":
    asyncio.run(main())
