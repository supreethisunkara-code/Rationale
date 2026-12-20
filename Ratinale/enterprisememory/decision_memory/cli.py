"""Command line: ingest, ask, decisions, show, flags, resolve, review, serve, demo."""
import argparse
import os
import sys
from pathlib import Path

from . import maintenance, qa, sources
from .llm import get_llm
from .pipeline import ingest
from .store import Memory

SAMPLE = Path(__file__).resolve().parent.parent / "sample_data"
DEMO_QUESTIONS = [
    "Why do we deploy only on Tuesdays and Thursdays?",
    "Why does billing use Postgres?",
    "Why do vendor contracts need legal review?",
    "What is our refund policy and why?",
]


def _units(args):
    units = []
    for p in args.slack or []:
        units += sources.load_slack(p)
    for p in args.email or []:
        units += sources.load_emails(p)
    for p in args.docs or []:
        units += sources.load_docs(p)
    return units


def main(argv=None):
    ap = argparse.ArgumentParser(prog="decision-memory", description="Remember why the company decided what it decided.")
    ap.add_argument("--db", default=os.environ.get("DM_DB", "decision_memory.db"))
    ap.add_argument("--mock", action="store_true", help="force the offline heuristic LLM")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("ingest", help="company sources -> decision extractor -> memory")
    p.add_argument("--slack", nargs="*"); p.add_argument("--email", nargs="*"); p.add_argument("--docs", nargs="*")
    p = sub.add_parser("ask", help="ask 'why?'"); p.add_argument("question", nargs="+")
    p = sub.add_parser("decisions", help="list decisions"); p.add_argument("--status")
    p = sub.add_parser("show", help="show one decision"); p.add_argument("id", type=int)
    p = sub.add_parser("flags", help="list flags"); p.add_argument("--all", action="store_true")
    p = sub.add_parser("resolve", help="resolve a flag: retire | keep | update")
    p.add_argument("flag_id", type=int); p.add_argument("action", choices=["retire", "keep", "update"])
    p.add_argument("--text", help="new decision text (for update)")
    p = sub.add_parser("review", help="flag old decisions with no recorded outcome")
    p.add_argument("--days", type=int, default=730)
    p = sub.add_parser("serve", help="web UI"); p.add_argument("--port", type=int, default=8000)
    sub.add_parser("demo", help="ingest the bundled sample data and ask sample questions")
    a = ap.parse_args(argv)

    if a.cmd == "demo":
        a.db = os.environ.get("DM_DB", "demo.db")
        Path(a.db).unlink(missing_ok=True)
    mem, llm = Memory(a.db), get_llm(a.mock or a.cmd == "demo" and not os.environ.get("ANTHROPIC_API_KEY"))
    print(f"[db={a.db} llm={llm.name}]", file=sys.stderr)

    if a.cmd in ("ingest", "demo"):
        if a.cmd == "demo":
            a.slack, a.email, a.docs = [SAMPLE / "slack"], [SAMPLE / "emails"], [SAMPLE / "docs"]
        stats = ingest(mem, llm, _units(a))
        print("\n" + ", ".join(f"{k}={v}" for k, v in stats.items()))
        if a.cmd == "demo":
            maintenance.review_stale(mem, 730)
            print("\n=== Open flags ===")
            _print_flags(mem)
            for q in DEMO_QUESTIONS:
                print(f"\n=== Q: {q}\n" + qa.render(qa.ask(mem, llm, q)))
    elif a.cmd == "ask":
        print(qa.render(qa.ask(mem, llm, " ".join(a.question))))
    elif a.cmd == "decisions":
        for d in mem.list_decisions(a.status):
            print(f"D{d['id']:<3} {d['decided_at']}  [{d['status']:<7}] {d['title']}  — {d['owner']}")
    elif a.cmd == "show":
        d = mem.get_decision(a.id)
        if not d:
            sys.exit(f"no decision D{a.id}")
        for k in ("title", "status", "decision", "reasoning", "decided_at", "owner", "topic"):
            print(f"{k:>10}: {d[k]}")
        print(f"{'people':>10}: " + ", ".join(f"{p['name']} ({p['role']})" for p in d["people"]))
        print(f"{'outcomes':>10}: " + ("; ".join(o["description"] for o in d["outcomes"]) or "-"))
        print(f"{'source':>10}: {d['source']['kind']} {d['source']['ref']}")
        for l in d["links"]:
            arrow = "→" if l["direction"] == "out" else "←"
            print(f"{'link':>10}: {l['relation']} {arrow} D{l['other_id']} {l['other_title']}")
    elif a.cmd == "flags":
        _print_flags(mem, None if a.all else "open")
    elif a.cmd == "resolve":
        f = mem.resolve_flag(a.flag_id, a.action, a.text)
        print(f"flag #{f['id']} resolved: {f['resolution']}")
    elif a.cmd == "review":
        ids = maintenance.review_stale(mem, a.days)
        print(f"{len(ids)} stale-decision flag(s) raised")
    elif a.cmd == "serve":
        from .web import serve
        serve(mem, llm, a.port)


def _print_flags(mem, status="open"):
    flags = mem.list_flags(status)
    if not flags:
        print("(none)")
    for f in flags:
        print(f"#{f['id']} [{f['status']}] {f['kind']} → {f['owner']}: D{f['decision_id']}"
              + (f" vs D{f['new_decision_id']}" if f["new_decision_id"] else "") + f"\n    {f['explanation']}")


if __name__ == "__main__":
    main()