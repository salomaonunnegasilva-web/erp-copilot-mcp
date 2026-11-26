"""Command line: erp-copilot serve | init-db | ingest | eval | agent-eval | check"""

from __future__ import annotations

import argparse
import json
import sys


def _serve(args: argparse.Namespace) -> int:
    from .server import run

    run(transport=args.transport, host=args.host, port=args.port)
    return 0


def _init_db(args: argparse.Namespace) -> int:
    from .db_init import init_db

    print(json.dumps(init_db(sql_dir=args.sql_dir), indent=2))
    return 0


def _ingest(args: argparse.Namespace) -> int:
    from .ingest import ingest

    stats = ingest(docs_dir=args.docs_dir, rebuild=args.rebuild)
    print(json.dumps(stats, indent=2))
    return 0


def _eval(args: argparse.Namespace) -> int:
    from .evals import main as eval_main

    return eval_main(suites=args.suite, json_path=args.json, summary_path=args.summary, min_score=args.min_score)


def _agent_eval(args: argparse.Namespace) -> int:
    from .agent_eval import main as agent_main

    return agent_main(model=args.model, cases_path=args.cases, json_path=args.json)


def _check(args: argparse.Namespace) -> int:
    """Smoke test the deployment: connectivity, read-only enforcement, indexed documents."""
    from .db import fetch_all
    from .erp_tools import run_readonly_query

    ok = True
    _, rows = fetch_all(
        "SELECT current_user AS role, erp.today() AS as_of, "
        "current_setting('default_transaction_read_only') AS read_only"
    )
    print(f"connected as {rows[0]['role']}, snapshot {rows[0]['as_of']}, read_only={rows[0]['read_only']}")
    if rows[0]["read_only"] != "on":
        print("FAIL: the server connection is not read-only")
        ok = False
    try:
        fetch_all("CREATE TEMP TABLE should_fail (x int)")
        print("FAIL: a write succeeded on the server connection")
        ok = False
    except Exception as e:
        print(f"ok: writes are rejected by Postgres ({type(e).__name__})")
    denied = run_readonly_query("DELETE FROM erp.invoices")
    print("ok: SQL guard denies writes" if denied.get("denied") else "FAIL: SQL guard allowed a DELETE")
    ok = ok and bool(denied.get("denied"))
    try:
        _, docs = fetch_all("SELECT count(DISTINCT source_file) AS docs, count(*) AS chunks FROM docs.chunks")
        print(f"ok: {docs[0]['docs']} documents / {docs[0]['chunks']} chunks indexed")
    except Exception as e:
        print(f"FAIL: documents are not indexed yet (run `erp-copilot ingest`): {type(e).__name__}")
        ok = False
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="erp-copilot", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", help="run the MCP server")
    p.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.set_defaults(func=_serve)

    p = sub.add_parser(
        "init-db", help="create the read-only role, schema and sample data on a managed Postgres (idempotent)"
    )
    p.add_argument("--sql-dir", default="db/init")
    p.set_defaults(func=_init_db)

    p = sub.add_parser("ingest", help="index the PDFs/Markdown in DOCS_DIR")
    p.add_argument("--docs-dir")
    p.add_argument(
        "--rebuild", action="store_true", help="drop and recreate the index (needed after changing EMBEDDING_DIM)"
    )
    p.set_defaults(func=_ingest)

    p = sub.add_parser("eval", help="run the deterministic eval suite (retrieval, tools, guard)")
    p.add_argument(
        "--suite", nargs="*", default=["retrieval", "tools", "guard"], choices=["retrieval", "tools", "guard"]
    )
    p.add_argument("--json", help="write full results as JSON to this path")
    p.add_argument("--summary", help="append a Markdown summary to this path (e.g. $GITHUB_STEP_SUMMARY)")
    p.add_argument("--min-score", type=float, default=0.9)
    p.set_defaults(func=_eval)

    p = sub.add_parser("agent-eval", help="end-to-end eval with Claude choosing tools (needs ANTHROPIC_API_KEY)")
    p.add_argument("--model")
    p.add_argument("--cases", default=None)
    p.add_argument("--json")
    p.set_defaults(func=_agent_eval)

    p = sub.add_parser("check", help="verify connectivity, read-only enforcement and the document index")
    p.set_defaults(func=_check)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
