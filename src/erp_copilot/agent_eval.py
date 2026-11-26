"""End-to-end agent eval: Claude answers real questions using the MCP tools, and we score the run.

Checks per case: did the model call the expected tool(s), does the answer contain the facts an oracle
SQL query says it must, and does it cite the right document page. Needs ANTHROPIC_API_KEY and
`pip install '.[agent-eval]'`. Each run costs a few cents; it is not part of CI by default.

    erp-copilot agent-eval                       # model from EVAL_MODEL, default below
    erp-copilot agent-eval --model <model-id> --json evals/results/agent.json
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any

from .config import get_settings
from .evals import load_jsonl, oracle
from .server import INSTRUCTIONS, create_server

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TURNS = 8


def _block_to_param(block: Any) -> dict[str, Any] | None:
    if block.type == "text":
        return {"type": "text", "text": block.text}
    if block.type == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    return None


async def tools_for_anthropic(server) -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
        for t in await server.list_tools()
    ]


async def run_case(client, server, model: str, tools: list[dict], case: dict) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [{"role": "user", "content": case["question"]}]
    used: list[str] = []
    answer = "(no final answer within the turn limit)"
    for _ in range(MAX_TURNS):
        resp = await asyncio.to_thread(
            client.messages.create, model=model, max_tokens=1500, system=INSTRUCTIONS, tools=tools, messages=messages
        )
        messages.append({"role": "assistant", "content": [p for b in resp.content if (p := _block_to_param(b))]})
        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        if not tool_uses:
            answer = "".join(b.text for b in resp.content if b.type == "text").strip()
            break
        results = []
        for tu in tool_uses:
            used.append(tu.name)
            try:
                r = await server.call_tool(tu.name, dict(tu.input))
                text = (
                    json.dumps(r.structured_content, default=str)
                    if r.structured_content is not None
                    else " ".join(getattr(c, "text", "") for c in r.content)
                )
                is_error = bool(r.is_error)
            except Exception as e:  # argument validation errors surface to the model, like over the wire
                text, is_error = f"Error: {e}", True
            results.append({"type": "tool_result", "tool_use_id": tu.id, "content": text[:20000], "is_error": is_error})
        messages.append({"role": "user", "content": results})
    return {
        "id": case["id"],
        "question": case["question"],
        "tools_used": used,
        "answer": answer,
        **score(case, used, answer),
    }


def score(case: dict, used: list[str], answer: str) -> dict[str, Any]:
    checks: dict[str, bool] = {"tools": set(case.get("expected_tools", [])).issubset(used)}
    text = answer.lower()
    if "mention_oracle_sql" in case:
        expected = [str(v) for v in oracle(case["mention_oracle_sql"])]
        checks["facts"] = all(v.lower() in text for v in expected)
    if "must_mention_any" in case:
        checks["mentions"] = any(m.lower() in text for m in case["must_mention_any"])
    if "must_cite" in case:
        c = case["must_cite"]
        pattern = rf"{re.escape(c['title_contains'])}.{{0,80}}?(?:p\.|page)\s*{c['page']}\b"
        checks["citation"] = re.search(pattern, answer, re.IGNORECASE | re.DOTALL) is not None
    return {"checks": checks, "passed": all(checks.values())}


async def run(client, model: str, cases: list[dict]) -> list[dict[str, Any]]:
    server = create_server()
    tools = await tools_for_anthropic(server)
    return [await run_case(client, server, model, tools, case) for case in cases]


def main(model: str | None = None, cases_path: str | None = None, json_path: str | None = None) -> int:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Set ANTHROPIC_API_KEY to run the agent eval.")
        return 2
    try:
        import anthropic
    except ImportError:
        print("Install the extra first: pip install '.[agent-eval]'")
        return 2
    model = model or os.environ.get("EVAL_MODEL", DEFAULT_MODEL)
    path = Path(cases_path or Path(get_settings().evals_dir) / "agent_cases.jsonl")
    results = asyncio.run(run(anthropic.Anthropic(), model, load_jsonl(path)))
    for r in results:
        flags = " ".join(f"{k}={'ok' if v else 'FAIL'}" for k, v in r["checks"].items())
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['id']}  tools={r['tools_used']}  {flags}")
    passed = sum(r["passed"] for r in results)
    print(f"\nAgent eval ({model}): {passed}/{len(results)} passed")
    if json_path:
        Path(json_path).parent.mkdir(parents=True, exist_ok=True)
        Path(json_path).write_text(json.dumps({"model": model, "results": results}, indent=2, default=str))
    return 0 if passed == len(results) else 1
