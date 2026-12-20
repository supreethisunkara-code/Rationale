"""Question path: employee asks "why?" -> recall linked decisions -> reason -> answer with sources."""
import re

DEC_REF = re.compile(r"\[D(\d+)\]")


def recall(mem, question: str, limit: int = 4):
    """Top matches plus one hop of linked decisions (supersedes / contradicts / related)."""
    hits = mem.search(question, limit=limit)
    ordered, seen = [], set()
    for h in hits:
        if h["id"] not in seen:
            seen.add(h["id"])
            ordered.append(h)
    for h in list(ordered):
        for l in h["links"]:
            if l["other_id"] not in seen:
                seen.add(l["other_id"])
                ordered.append(mem.get_decision(l["other_id"]))
    return ordered


def _brief(d):
    return {k: d.get(k) for k in ("id", "title", "decision", "reasoning", "decided_at", "owner", "status",
                                   "people", "outcomes", "links")} | {"source": d.get("source")}


def ask(mem, llm, question: str) -> dict:
    decisions = recall(mem, question)
    if not decisions:
        return {"question": question, "answer": "I couldn't find a recorded decision that answers that.",
                "confidence": "low", "decisions": [], "sources": []}
    res = llm.complete_json("answer", {"question": question, "decisions": [_brief(d) for d in decisions]})
    by_id = {d["id"]: d for d in decisions}
    cited = [i for i in res.get("cited_ids", []) if i in by_id]
    cited += [int(i) for i in DEC_REF.findall(res.get("answer", "")) if int(i) in by_id and int(i) not in cited]
    cited = cited or [decisions[0]["id"]]
    sources, seen = [], set()
    for i in cited:
        d = by_id[i]
        s = d.get("source") or {}
        key = (s.get("kind"), s.get("ref"))
        if key in seen:
            continue
        seen.add(key)
        sources.append({"decision_id": i, "kind": s.get("kind"), "ref": s.get("ref"), "title": s.get("title"),
                        "author": s.get("author") or d.get("owner"), "date": d.get("decided_at"),
                        "quote": d.get("quote", "")})
    return {"question": question, "answer": res.get("answer", ""), "confidence": res.get("confidence", "medium"),
            "decisions": [by_id[i] for i in cited], "sources": sources}


def render(ans: dict) -> str:
    out = [ans["answer"], ""]
    for d in ans["decisions"]:
        people = ", ".join(f"{p['name']} ({p['role']})" for p in d["people"])
        out += [f"  D{d['id']} [{d['status']}] {d['title']}",
                f"    who:     {people or d['owner']}",
                f"    when:    {d['decided_at']}",
                f"    why:     {d['reasoning'] or '— not recorded —'}",
                f"    outcome: {'; '.join(o['description'] for o in d['outcomes']) or '— none recorded —'}"]
    if ans["sources"]:
        out.append("\nSources:")
        for s in ans["sources"]:
            out.append(f"  [D{s['decision_id']}] {s['kind']} · {s['ref']} · {s['author']} · {s['date']}"
                       + (f'\n      "{s["quote"]}"' if s["quote"] else ""))
    out.append(f"\n(confidence: {ans['confidence']})")
    return "\n".join(out)