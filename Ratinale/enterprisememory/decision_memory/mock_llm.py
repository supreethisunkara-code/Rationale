"""Offline heuristic stand-in for the LLM. Good enough to demo and test the pipeline end to end;
swap in ClaudeLLM (set ANTHROPIC_API_KEY) for real-world quality."""
import re

from .textutil import jaccard, keywords, overlap, shared_keywords

DEC = re.compile(
    r"(\bwe(?:'ve| have)? decided\b|\bdecision\s*:|\bdecided to\b|\bwe(?:'re| are) going with\b|\blet'?s go with\b"
    r"|\bgoing with\b|\bagreed to\b|\bfrom now on\b|\bwe(?:'re| are| will be) (?:moving|switching|migrating)\b"
    r"|\bwe will now\b)", re.I)
OUT = re.compile(
    r"(\bupdate\s*:|\boutcome\s*:|\bresult\s*:|\bturned out\b|\bas a result\b"
    r"|\bafter (?:the |we |moving|switching|migrating)\w*)", re.I)
CONNECT = re.compile(r"\b(because|since|so that|due to|given that)\b", re.I)
REASON_LINE = re.compile(r"^\s*(reason|rationale|why)\s*:\s*(.*)$", re.I)
HYPO = re.compile(r"^\s*(should we|can we|do we|could we|if we|maybe|what if)\b", re.I)
SUPERSEDE_CUE = re.compile(r"(instead of|replac|no longer|stop |from now on|switch|moving (?:to|away)|supersed|retire)", re.I)
POS = {"dropped", "reduced", "improved", "faster", "fewer", "fixed", "saved", "decreased", "better", "smoother",
       "eliminated", "cut"}
NEG = {"worse", "slower", "broke", "broken", "regret", "rollback", "complaints", "increased",
       "outage", "failed"}


def _sentences(text):
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _clean(s):
    return s.strip(" \t-*•#>").strip()


def _title(decision):
    t = re.sub(r"^(we(?:'ve| have)? decided( to)?|decision\s*:|let'?s( go with)?|from now on,?|"
               r"we(?:'re| are) going with|we will now)\s*", "", decision, flags=re.I).strip(" .,;")
    words = t.split()
    t = " ".join(words[:11])
    return (t[:1].upper() + t[1:]) if t else decision[:60]


def _sentiment(text):
    w = set(re.findall(r"[a-z]+", text.lower()))
    p, n = len(w & POS), len(w & NEG)
    return "positive" if p > n else "negative" if n > p else "neutral"


class MockLLM:
    name = "mock-heuristic"

    def complete_json(self, task, payload):
        return getattr(self, f"_{task}")(payload)

    # ---- extract ----------------------------------------------------------
    def _extract(self, payload):
        msgs = payload["messages"]
        flat = []  # (author, ts, sentence)
        for m in msgs:
            for s in _sentences(m["text"]):
                flat.append((m["author"], m["ts"], _clean(s)))
        authors = []
        for m in msgs:
            if m["author"] not in authors:
                authors.append(m["author"])
        decisions, outcomes = [], []
        for i, (author, ts, s) in enumerate(flat):
            if not s or s.endswith("?") or HYPO.match(s):
                continue
            if DEC.search(s):
                decision, reasoning = s, ""
                m = CONNECT.search(s)
                if m and m.start() > 10:
                    decision, reasoning = s[:m.start()].rstrip(" ,;—-"), s[m.end():].strip(" ,.;")
                decision = re.sub(r"^decision\s*:\s*", "", decision, flags=re.I).strip(" .")
                if not reasoning:
                    for j in range(i + 1, min(i + 3, len(flat))):
                        rl = REASON_LINE.match(flat[j][2])
                        if rl:
                            reasoning = rl.group(2).strip(" .")
                            break
                        if re.match(r"^because\b", flat[j][2], re.I):
                            reasoning = re.sub(r"^because\s*", "", flat[j][2], flags=re.I).strip(" .")
                            break
                reasoning = (reasoning[:1].upper() + reasoning[1:]) if reasoning else ""
                mentions = re.findall(r"@([A-Z][a-z]+(?: [A-Z][a-z]+)?)", s)
                people = [{"name": author, "role": "decider"}]
                people += [{"name": a, "role": "participant"} for a in authors if a != author]
                people += [{"name": n, "role": "affected"} for n in mentions if n not in authors]
                decisions.append({
                    "title": _title(decision), "decision": decision + ".", "reasoning": reasoning,
                    "topic": " ".join(keywords(decision)[:3]), "decided_at": (ts or "")[:10],
                    "owner": author, "people": people, "quote": s,
                })
            elif OUT.search(s) and not REASON_LINE.match(s):
                outcomes.append({"about": s, "description": re.sub(r"^(update|outcome|result)\s*:\s*", "", s, flags=re.I),
                                 "sentiment": _sentiment(s)})
        return {"decisions": decisions, "outcomes": outcomes}

    # ---- conflict ---------------------------------------------------------
    def _conflict(self, payload):
        new = payload["new"]
        ntext = f"{new['title']} {new.get('topic', '')} {new['decision']}"
        findings = []
        for c in payload["candidates"]:
            ctext = f"{c['title']} {c.get('topic', '')} {c['decision']}"
            shared = shared_keywords(ntext, ctext)
            ov = overlap(ntext, ctext)
            if jaccard(new["decision"], c["decision"]) >= 0.8:
                rel, why = "duplicate", "Same decision restated."
            elif ov >= 0.4 and len(shared) >= 2:
                newer = (new.get("decided_at") or "") >= (c.get("decided_at") or "")
                if not newer:
                    rel, why = "related", "Covers the same area as an older decision."
                elif SUPERSEDE_CUE.search(new["decision"]) or SUPERSEDE_CUE.search(new.get("reasoning", "")):
                    rel = "supersedes"
                    why = (f"New decision '{new['title']}' ({new.get('decided_at')}) appears to replace "
                           f"'{c['title']}' ({c.get('decided_at')}). Shared topic: {', '.join(shared[:4])}.")
                else:
                    rel = "contradicts"
                    why = (f"'{new['title']}' ({new.get('decided_at')}) and '{c['title']}' "
                           f"({c.get('decided_at')}) both govern {', '.join(shared[:4])} and may not both hold.")
            elif shared and ov >= 0.25:
                rel, why = "related", f"Related area: {', '.join(shared[:3])}."
            else:
                continue
            findings.append({"other_id": c["id"], "relation": rel, "explanation": why})
        return {"findings": findings}

    # ---- answer -----------------------------------------------------------
    def _answer(self, payload):
        decs = payload["decisions"]
        if not decs:
            return {"answer": "I couldn't find a recorded decision that answers that.",
                    "cited_ids": [], "confidence": "low"}
        d = decs[0]
        who = d.get("owner") or "someone"
        parts = [f"{d['title']} [D{d['id']}]. {who} decided this on {d.get('decided_at') or 'an unknown date'}."]
        parts.append("Why: " + (d["reasoning"] + "." if d.get("reasoning") else "no reasoning was recorded in the sources."))
        if d["outcomes"]:
            parts.append("Outcome: " + "; ".join(o["description"].rstrip(".") for o in d["outcomes"]) + ".")
        else:
            parts.append("Outcome: none recorded yet.")
        cited = [d["id"]]
        for l in d["links"]:
            o = f"D{l['other_id']} ({l['other_title']}, {l['other_date']}, {l['other_owner']})"
            if l["relation"] == "supersedes" and l["direction"] == "in":
                parts.append(f"Heads up: {o} appears to supersede this decision"
                             + (" — it is flagged for the owner to retire or update." if d["status"] == "flagged" else "."))
                cited.append(l["other_id"])
            elif l["relation"] == "contradicts" and l["direction"] == "in":
                parts.append(f"Heads up: {o} may contradict this decision; it is under review.")
                cited.append(l["other_id"])
            elif l["relation"] == "supersedes" and l["direction"] == "out":
                pending = l["other_status"] == "flagged"
                parts.append(f"This {'appears to replace' if pending else 'replaced'} {o}"
                             + (" — owner review pending." if pending else "."))
                cited.append(l["other_id"])
        if d["status"] == "retired":
            parts.append("Note: this decision has been retired and is no longer in force.")
        return {"answer": " ".join(parts), "cited_ids": cited, "confidence": "medium"}