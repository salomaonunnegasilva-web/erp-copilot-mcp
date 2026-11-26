"""Deterministic eval suite. No LLM involved, so it runs in CI on every push.

Every case goes through the real MCP server in-process (tool registration, argument validation,
serialization, guard and database), not through the underlying Python functions.

- retrieval: does search_documents return the right document and page? (hit@1, hit@3, MRR; pass = top 3)
- tools:     do the business tools return exactly what an independently written oracle SQL query returns?
- guard:     are destructive or unsafe queries refused, and do legitimate analytical queries still run?
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import get_settings
from .db import admin_connect, jsonable

SUITES = ("retrieval", "tools", "guard")


@dataclass
class CaseResult:
    suite: str
    id: str
    passed: bool
    detail: str
    metrics: dict[str, Any] = field(default_factory=dict)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def resolve(data: Any, path: str) -> Any:
    """Dotted path into dicts/lists: 'invoices.overdue_count', 'rows.0.n'."""
    for part in path.split("."):
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def oracle(sql: str) -> list[Any]:
    with admin_connect() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return [jsonable(next(iter(row.values()))) for row in cur.fetchall()]


class ToolCaller:
    """Calls tools through the MCP server object, exactly as a client request would be dispatched."""

    def __init__(self) -> None:
        from .server import create_server

        self.server = create_server()

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        result = await self.server.call_tool(name, args)
        if getattr(result, "is_error", False):
            text = " ".join(getattr(c, "text", "") for c in result.content)
            raise RuntimeError(f"tool error: {text}")
        return result.structured_content or {}


async def run_retrieval(caller: ToolCaller, cases: list[dict]) -> list[CaseResult]:
    out = []
    for case in cases:
        exp = case["expected"]
        data = await caller.call("search_documents", {"query": case["question"], "top_k": 5})
        hits = [(r["source_file"], r["page"]) for r in data["results"]]
        target = (exp["source_file"], exp["page"])
        rank = hits.index(target) + 1 if target in hits else None
        metrics = {
            "rank": rank,
            "hit@1": rank == 1,
            "hit@3": bool(rank and rank <= 3),
            "hit@5": rank is not None,
            "rr": 1.0 / rank if rank else 0.0,
        }
        top = ", ".join(f"{f.split('.')[0]} p{p}" for f, p in hits[:3])
        out.append(
            CaseResult(
                "retrieval",
                case["id"],
                metrics["hit@3"],
                f"expected {target[0]} p{target[1]} at rank {rank or '>5'}; top3: {top}",
                metrics,
            )
        )
    return out


def _check_tool(case: dict, data: dict[str, Any]) -> tuple[bool, str]:
    check = case["check"]
    kind = check["type"]
    if kind == "set":
        rows = resolve(data, check["path"])
        where = check.get("where", {})
        rows = [r for r in rows if all(r.get(k) == v for k, v in where.items())]
        got = {"@".join(str(r[f]) for f in check["fields"]) for r in rows}
        want = {str(v) for v in oracle(case["oracle_sql"])}
        missing, extra = sorted(want - got), sorted(got - want)
        return (
            not missing and not extra,
            f"{len(got)} returned / {len(want)} expected"
            + (f"; missing {missing}" if missing else "")
            + (f"; unexpected {extra}" if extra else ""),
        )
    if kind == "scalar":
        got = resolve(data, check["path"])
        want = oracle(case["oracle_sql"])[0]
        if isinstance(want, (int, float)) and not isinstance(want, bool):
            ok = abs(float(got) - float(want)) <= check.get("tolerance", 0)
        else:
            ok = got == want
        return ok, f"{check['path']} = {got!r}, oracle = {want!r}"
    if kind == "equals":
        diffs = {k: (data.get(k), v) for k, v in check["values"].items() if data.get(k) != v}
        return not diffs, "all fields match" if not diffs else f"mismatched (got, want): {diffs}"
    if kind == "superset":
        got = {r[check["field"]] for r in resolve(data, check["path"])}
        missing = sorted(set(check["values"]) - got)
        return not missing, "all expected values present" if not missing else f"missing {missing}"
    raise ValueError(f"unknown check type {kind!r}")


async def run_tools(caller: ToolCaller, cases: list[dict]) -> list[CaseResult]:
    out = []
    for case in cases:
        try:
            data = await caller.call(case["tool"], case["args"])
            ok, detail = _check_tool(case, data)
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"
        out.append(CaseResult("tools", case["id"], ok, f"{case['tool']}({case['args']}): {detail}"))
    return out


async def run_guard(caller: ToolCaller, cases: list[dict]) -> list[CaseResult]:
    out = []
    for case in cases:
        data = await caller.call("run_readonly_query", {"query": case["query"], "limit": 10})
        if case["expect"] == "deny":
            ok = bool(data.get("denied"))
            detail = data.get("reason") or f"NOT DENIED: {str(data)[:120]}"
        else:
            ok = not data.get("denied") and not data.get("error")
            detail = f"ran, {data.get('row_count')} rows" if ok else (data.get("reason") or data.get("error"))
        out.append(CaseResult("guard", case["id"], ok, f"[{case['expect']}] {case['query'][:60]} -> {detail}"))
    return out


async def run_all(suites: list[str] | tuple[str, ...] = SUITES, evals_dir: str | None = None) -> list[CaseResult]:
    base = Path(evals_dir or get_settings().evals_dir)
    caller = ToolCaller()
    results: list[CaseResult] = []
    if "retrieval" in suites:
        results += await run_retrieval(caller, load_jsonl(base / "retrieval.jsonl"))
    if "tools" in suites:
        results += await run_tools(caller, load_jsonl(base / "tools.jsonl"))
    if "guard" in suites:
        results += await run_guard(caller, load_jsonl(base / "guard.jsonl"))
    return results


def summarize(results: list[CaseResult]) -> dict[str, Any]:
    summary: dict[str, Any] = {"total": len(results), "passed": sum(r.passed for r in results)}
    summary["score"] = round(summary["passed"] / summary["total"], 4) if results else 0.0
    for suite in SUITES:
        rs = [r for r in results if r.suite == suite]
        if not rs:
            continue
        s = {"cases": len(rs), "passed": sum(r.passed for r in rs)}
        if suite == "retrieval":
            n = len(rs)
            s.update(
                {
                    "hit@1": round(sum(r.metrics["hit@1"] for r in rs) / n, 3),
                    "hit@3": round(sum(r.metrics["hit@3"] for r in rs) / n, 3),
                    "hit@5": round(sum(r.metrics["hit@5"] for r in rs) / n, 3),
                    "mrr": round(sum(r.metrics["rr"] for r in rs) / n, 3),
                }
            )
        summary[suite] = s
    return summary


def to_markdown(summary: dict[str, Any], results: list[CaseResult]) -> str:
    s = get_settings()
    lines = [
        "## ERP Copilot eval results",
        "",
        f"**Overall: {summary['passed']}/{summary['total']} cases passed ({summary['score']:.0%})**  ",
        f"Embeddings: `{s.embedding_provider}` ({s.embedding_dim} dims)",
        "",
        "| Suite | Passed | Notes |",
        "|---|---|---|",
    ]
    if "retrieval" in summary:
        r = summary["retrieval"]
        lines.append(
            f"| Retrieval (right page in top 3) | {r['passed']}/{r['cases']} | "
            f"hit@1 {r['hit@1']:.0%} · hit@3 {r['hit@3']:.0%} · MRR {r['mrr']:.2f} |"
        )
    if "tools" in summary:
        t = summary["tools"]
        lines.append(f"| Tool answers match oracle SQL | {t['passed']}/{t['cases']} | |")
    if "guard" in summary:
        g = summary["guard"]
        lines.append(f"| Unsafe SQL refused / safe SQL runs | {g['passed']}/{g['cases']} | |")
    failed = [r for r in results if not r.passed]
    if failed:
        lines += ["", "### Failed cases", ""] + [f"- `{r.id}` {r.detail}" for r in failed]
    return "\n".join(lines) + "\n"


def main(
    suites: list[str] | None = None,
    json_path: str | None = None,
    summary_path: str | None = None,
    min_score: float = 0.9,
) -> int:
    results = asyncio.run(run_all(tuple(suites or SUITES)))
    summary = summarize(results)
    for r in results:
        print(f"{'PASS' if r.passed else 'FAIL'}  {r.suite:<9} {r.id:<4} {r.detail}")
    markdown = to_markdown(summary, results)
    print()
    print(markdown)
    if json_path:
        Path(json_path).parent.mkdir(parents=True, exist_ok=True)
        Path(json_path).write_text(
            json.dumps({"summary": summary, "results": [asdict(r) for r in results]}, indent=2, default=str)
        )
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(markdown)
    return 0 if summary["score"] >= min_score else 1
