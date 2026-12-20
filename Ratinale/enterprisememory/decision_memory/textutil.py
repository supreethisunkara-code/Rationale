"""Small text helpers shared by the store, the pipelines and the offline mock LLM."""
import re

STOP = set(
    """a an the and or but if then of to in on at for from by with without is are was were be been being
    do does did we our us you your they their it its this that these those as so not no yes can could
    should would will shall may might must have has had i me my he she him her them there here what why
    how when who which whom about into over under than too very just also only more most any all each
    both few other some such own same up down out off again further once
    decided decide decision agreed approved going go goes use using used moving switching instead
    now from""".split()
)


def stem(w: str) -> str:
    if len(w) > 5 and w.endswith("ing"):
        return w[:-3]
    if len(w) > 4 and w.endswith("ed"):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def keywords(text: str) -> list:
    """Ordered, de-duplicated, lightly stemmed content words."""
    out, seen = [], set()
    for t in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if t in STOP or (len(t) < 3 and not t.isdigit()):
            continue
        t = stem(t)
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def shared_keywords(a: str, b: str) -> list:
    kb = set(keywords(b))
    return [k for k in keywords(a) if k in kb]


def overlap(a: str, b: str) -> float:
    ka, kb = set(keywords(a)), set(keywords(b))
    if not ka or not kb:
        return 0.0
    return len(ka & kb) / min(len(ka), len(kb))


def jaccard(a: str, b: str) -> float:
    ka, kb = set(keywords(a)), set(keywords(b))
    if not ka or not kb:
        return 0.0
    return len(ka & kb) / len(ka | kb)


def fts_query(text: str) -> str:
    """Build a safe FTS5 OR-query from free text."""
    toks = []
    for t in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if t in STOP or (len(t) < 3 and not t.isdigit()):
            continue
        if t not in toks:
            toks.append(t)
    return " OR ".join(f'"{t}"' for t in toks[:24])