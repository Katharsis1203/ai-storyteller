"""Locate the player's wording for intent checks without granting mechanical bonuses."""
import re

_FILLER = frozenset("i me my the a an and then to from on in at of it with up for this that".split())


def content_terms(text):
    return set(re.findall(r"\w+", text.casefold())) - _FILLER


def intent_span(action, evidence, command=None):
    """Prefer a literal span. A paraphrase needs a unique anchor in the current turn."""
    evidence = evidence.strip()
    if not evidence:
        return None
    match = re.search(r"(?<!\w)" + re.escape(evidence) + r"(?!\w)", action, re.I)
    if match:
        return match[0]

    terms = content_terms(evidence)
    clauses = re.split(r"[.!?;\n]+|\b(?:and\s+then|then|and)\b", action, flags=re.I)
    ranked = sorted(((len(terms & content_terms(part)), part.strip()) for part in clauses), reverse=True)
    score, span = ranked[0]
    if not score or (len(ranked) > 1 and ranked[1][0] == score):
        return None
    # A lone shared verb with a different object is insufficient.
    if score == 1 and terms != content_terms(span):
        identifiers = (getattr(command, field, None) for field in ("target", "item", "actor", "product"))
        named = {word for key in identifiers if key for word in key.casefold().split("_")}
        if not terms & content_terms(span) & named:
            return None
    return span
