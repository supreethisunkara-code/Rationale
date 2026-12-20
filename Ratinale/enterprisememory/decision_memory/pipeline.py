"""Build-memory path: company sources -> decision extractor -> hindsight memory (+ maintenance on each new decision)."""
from collections import Counter

from . import maintenance
from .extractor import extract
from .textutil import shared_keywords


def attach_outcome(mem, o: dict, source_id: int, ts: str) -> bool:
    for cand in mem.search(o["about"] + " " + o["description"], limit=4):
        if len(shared_keywords(o["about"] + " " + o["description"], f"{cand['title']} {cand['decision']}")) >= 2:
            mem.add_outcome(cand["id"], o["description"], o["sentiment"], source_id, (ts or "")[:10])
            return True
    return False


def ingest(mem, llm, units, log=print) -> Counter:
    stats = Counter()
    for u in sorted(units, key=lambda u: u.first_ts() or ""):  # oldest first, so later decisions get checked against earlier
        if mem.has_source(u.kind, u.ref):
            stats["sources_skipped"] += 1
            continue
        sid = mem.add_source(u.kind, u.ref, u.title, u.author(), u.first_ts(), u.text())
        stats["sources"] += 1
        res = extract(llm, u)
        for d in res["decisions"]:
            did = mem.add_decision(d, sid)
            stats["decisions"] += 1
            log(f"+ D{did} {d['title']}  ({u.kind}, {d['decided_at']}, {d['owner']})")
            stats["flags"] += len(maintenance.check_new_decision(mem, llm, did, log))
        for o in res["outcomes"]:
            if attach_outcome(mem, o, sid, u.messages[-1].ts if u.messages else ""):
                stats["outcomes"] += 1
            else:
                stats["outcomes_unmatched"] += 1
    return stats