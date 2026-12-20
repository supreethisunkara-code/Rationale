"""Maintenance path: a new decision arrives -> conflict check (outdated or contradicting?) -> flag to owner."""
import datetime as dt
import json
import os
import urllib.request
from pathlib import Path

OUTBOX = Path(os.environ.get("DM_OUTBOX", "flag_outbox.jsonl"))


def _compact(d):
    return {k: d.get(k) for k in ("id", "title", "decision", "reasoning", "topic", "decided_at", "owner", "status")}


def notify_owner(flag: dict, log=print):
    """Deliver a flag to its owner. Default: append to an outbox file. If SLACK_WEBHOOK_URL is set, also post there."""
    msg = {"flag_id": flag["id"], "owner": flag["owner"], "kind": flag["kind"], "explanation": flag["explanation"],
           "decision_id": flag["decision_id"], "new_decision_id": flag["new_decision_id"]}
    with OUTBOX.open("a") as f:
        f.write(json.dumps(msg) + "\n")
    hook = os.environ.get("SLACK_WEBHOOK_URL")
    if hook:
        text = (f":warning: *Decision {flag['kind']}* — {flag['owner'] or 'owner'}, please review "
                f"D{flag['decision_id']}: {flag['explanation']} (retire / keep / update)")
        try:
            req = urllib.request.Request(hook, data=json.dumps({"text": text}).encode(),
                                         headers={"content-type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
        except Exception as e:  # never let notification failure break ingestion
            log(f"  (slack notify failed: {e})")


def check_new_decision(mem, llm, new_id: int, log=print) -> list:
    """Compare a freshly stored decision with existing ones. Returns ids of flags raised."""
    new = mem.get_decision(new_id)
    cands = mem.search(f"{new['title']} {new['topic']} {new['decision']}", limit=6, exclude={new_id},
                       statuses={"active", "flagged"})
    if not cands:
        return []
    by_id = {c["id"]: c for c in cands}
    res = llm.complete_json("conflict", {"new": _compact(new), "candidates": [_compact(c) for c in cands]})
    flags = []
    for f in res.get("findings", []) or []:
        other = by_id.get(f.get("other_id"))
        rel = f.get("relation")
        if not other or rel in (None, "none"):
            continue
        why = f.get("explanation", "")
        if rel in ("supersedes", "contradicts"):
            mem.link(new_id, other["id"], rel, why)
            fid = mem.add_flag("outdated" if rel == "supersedes" else "contradiction",
                               other["id"], new_id, why, other["owner"])
            if other["status"] == "active":
                mem.set_status(other["id"], "flagged")
            notify_owner(mem.get_flag(fid), log)
            flags.append(fid)
            log(f"  ⚑ flag #{fid} → {other['owner']}: {rel} D{other['id']}")
        elif rel in ("duplicate", "related"):
            mem.link(new_id, other["id"], rel, why)
    return flags


def review_stale(mem, days: int = 730, today: str = None, log=print) -> list:
    """Flag active decisions older than `days` that have no recorded outcome, for owner review."""
    today = dt.date.fromisoformat(today) if today else dt.date.today()
    flags = []
    for d in mem.list_decisions("active"):
        if not d["decided_at"] or d["outcomes"]:
            continue
        age = (today - dt.date.fromisoformat(d["decided_at"][:10])).days
        if age >= days:
            why = f"'{d['title']}' was decided {age // 365}+ years ago ({d['decided_at']}) and has no recorded outcome; still valid?"
            fid = mem.add_flag("stale", d["id"], None, why, d["owner"])
            notify_owner(mem.get_flag(fid), log)
            flags.append(fid)
    return flags