"""Company-source loaders: Slack exports, .eml emails, markdown/text docs and meeting notes."""
import datetime as dt
import email
import email.utils
import json
import re
from dataclasses import dataclass, field
from email import policy
from pathlib import Path


@dataclass
class Message:
    author: str
    ts: str  # ISO date or datetime
    text: str


@dataclass
class Unit:
    kind: str
    ref: str
    title: str
    messages: list = field(default_factory=list)

    def first_ts(self):
        return self.messages[0].ts if self.messages else ""

    def author(self):
        return self.messages[0].author if self.messages else ""

    def text(self):
        return "\n".join(f"[{m.author}] {m.text}" for m in self.messages)


def _iso(ts) -> str:
    if ts is None:
        return ""
    s = str(ts)
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return dt.datetime.fromtimestamp(float(s), dt.timezone.utc).isoformat(timespec="seconds")
    return s


def load_slack(path) -> list:
    """Slack export JSON: a list of messages or {"channel": ..., "messages": [...]}. Threads are grouped."""
    units = []
    files = [Path(path)] if Path(path).is_file() else sorted(Path(path).rglob("*.json"))
    for f in files:
        data = json.loads(f.read_text())
        channel = f.parent.name if f.parent.name not in (".", "slack") else f.stem
        if isinstance(data, dict):
            channel = data.get("channel", f.stem)
            data = data.get("messages", [])
        groups = {}
        for m in data:
            ts = _iso(m.get("ts"))
            key = str(m.get("thread_ts") or ts[:10])
            groups.setdefault(key, []).append(
                Message(m.get("user_name") or m.get("user") or "Unknown", ts, m.get("text", "")))
        for key, msgs in groups.items():
            msgs.sort(key=lambda x: x.ts)
            units.append(Unit("slack", f"slack:#{channel}/{key}", f"#{channel}", msgs))
    return units


def load_emails(path) -> list:
    units = []
    files = [Path(path)] if Path(path).is_file() else sorted(Path(path).rglob("*.eml"))
    for f in files:
        msg = email.message_from_bytes(f.read_bytes(), policy=policy.default)
        name, addr = email.utils.parseaddr(str(msg.get("From", "")))
        author = name or addr or "Unknown"
        try:
            ts = email.utils.parsedate_to_datetime(str(msg.get("Date"))).isoformat(timespec="seconds")
        except Exception:
            ts = ""
        body = msg.get_body(("plain",))
        text = body.get_content() if body else ""
        units.append(Unit("email", f"email:{f.name}", str(msg.get("Subject", f.stem)),
                          [Message(author, ts, " ".join(text.split()) if "\n\n" not in text else text)]))
    return units


def load_docs(path) -> list:
    """Markdown/text docs and meeting notes. Optional header lines: Title:, Author:, Date:."""
    units = []
    files = [Path(path)] if Path(path).is_file() else sorted(
        p for p in Path(path).rglob("*") if p.suffix.lower() in (".md", ".txt"))
    for f in files:
        title, author, date, lines = f.stem, "Unknown", "", []
        for raw in f.read_text().splitlines():
            m = re.match(r"^\s*(title|author|owner|date)\s*:\s*(.+)$", raw, re.I)
            if m and not lines:
                k, v = m.group(1).lower(), m.group(2).strip()
                if k == "title":
                    title = v
                elif k in ("author", "owner"):
                    author = v
                else:
                    date = v
                continue
            line = raw.strip(" \t-*•#>").strip()
            if line:
                lines.append(line)
        if not date:
            date = dt.datetime.fromtimestamp(f.stat().st_mtime).date().isoformat()
        units.append(Unit("doc", f"doc:{f.name}", title, [Message(author, date, ln) for ln in lines]))
    return units