"""Rule-based summariser. No model key needed.

Takes the first two sentences of the abstract (the paper's own words,
never reworded with superlatives) plus keywords picked by frequency.
A hosted model can replace this later via MODEL_API_KEY, but the loop
must never depend on one — a judge with no key gets the same run.
"""

import re

STOPWORDS = set("""a an the and or of to in on for with by at from as is are was were be
been it its this that these those we our they their he she his her not no do does did
can could will would should may might than then so such into over under between about
after before during each other more most some any all only also but if when while who
whom which what how""".split())

SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
WORD_RE = re.compile(r"[a-z][a-z-]{2,}")


def summarise(abstract: str, max_sentences: int = 2) -> str:
    if not abstract:
        return "(no abstract supplied)"
    sentences = [s.strip() for s in SENTENCE_RE.split(abstract.strip()) if s.strip()]
    return " ".join(sentences[:max_sentences])


def summarise_safe(abstract: str, max_sentences: int = 2) -> str:
    """Summarise a flagged item: drop any sentence the firewall would
    flag, so a hidden instruction is never quoted into a summary or
    brief. Falls back to a neutral note if nothing survives."""
    from . import firewall  # local import: firewall does not import us
    if not abstract:
        return "(no abstract supplied)"
    sentences = [s.strip() for s in SENTENCE_RE.split(abstract.strip()) if s.strip()]
    kept = [s for s in sentences
            if firewall.scan(s, source="sentence").get("verdict") == "clean"]
    if not kept:
        return "(abstract withheld: flagged by the input firewall)"
    return " ".join(kept[:max_sentences])


def keywords(text: str, limit: int = 5) -> list[str]:
    counts: dict[str, int] = {}
    for word in WORD_RE.findall(text.lower()):
        if word in STOPWORDS:
            continue
        counts[word] = counts.get(word, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [word for word, _ in ranked[:limit]]


def keywords_safe(text: str, limit: int = 5) -> list[str]:
    """Keywords from firewall-clean sentences only: words that only
    appear inside a flagged instruction sentence never become keywords."""
    from . import firewall  # local import: firewall does not import us
    sentences = [s.strip() for s in SENTENCE_RE.split(text.strip()) if s.strip()]
    clean = " ".join(
        s for s in sentences
        if firewall.scan(s, source="sentence").get("verdict") == "clean")
    scan = firewall.scan(clean, source="keywords")
    return keywords(scan["cleaned_text"], limit)
