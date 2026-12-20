"""Decision extractor: LLM finds decisions, their reasoning and any reported outcomes in a source unit."""
import re


def _s(v) -> str:
    return " ".join(str(v or "").split())


def extract(llm, unit) -> dict:
    payload = {
        "source": {"kind": unit.kind, "ref": unit.ref, "title": unit.title},
        "messages": [{"author": m.author, "ts": m.ts, "text": m.text} for m in unit.messages],
    }
    raw = llm.complete_json("extract", payload)
    decisions, outcomes = [], []
    for d in raw.get("decisions", []) or []:
        decision = _s(d.get("decision"))
        if not decision:
            continue
        people = []
        for p in d.get("people") or []:
            name = _s(p.get("name") if isinstance(p, dict) else p)
            if name:
                people.append({"name": name, "role": _s(p.get("role", "participant")) if isinstance(p, dict) else "participant"})
        decisions.append({
            "title": _s(d.get("title")) or decision[:70],
            "decision": decision,
            "reasoning": _s(d.get("reasoning")),
            "topic": _s(d.get("topic")),
            "decided_at": _s(d.get("decided_at"))[:10] or (unit.first_ts() or "")[:10],
            "owner": _s(d.get("owner")) or unit.author(),
            "people": people,
            "quote": _s(d.get("quote")),
        })
    for o in raw.get("outcomes", []) or []:
        if _s(o.get("description")):
            outcomes.append({"about": _s(o.get("about")) or _s(o.get("description")),
                             "description": _s(o.get("description")),
                             "sentiment": _s(o.get("sentiment")) or "neutral"})
    return {"decisions": decisions, "outcomes": outcomes}