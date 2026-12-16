"""Select one workflow from the request text before making any model calls."""

import re
import unicodedata

from mealweek.workflow import run_workflow

# Public recipe references, e.g. b0_fruit, l2, d1_garlic, and portions.
CARD = re.compile(r"\b[a-z]+\d+(?:_[a-z0-9]+)*\b")
PORTION = re.compile(r"\b\d+(?:[.,]\d+)?\s*порц\w*")
ORDER = re.compile(
    r"\b(?:если|иначе|сначала|затем|приоритет\w*|очеред\w*|по\s+порядку|в\s+порядке|"
    r"перв\w*|втор\w*|следующ\w*|запасн\w*|альтернатив\w*|либо|взамен|"
    r"при\s+(?:отказе|неудаче|нарушении|превышении))\b|→|->"
)


def route(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    options = len(set(CARD.findall(text))) >= 2 or len(PORTION.findall(text)) >= 2
    return "agent_v4" if options and ORDER.search(text) else "baseline_v3"


def run_hybrid(public, catalog, client, *, max_calls=6):
    method = route(public["text"])
    return method, run_workflow(public, catalog, client, method=method, max_calls=max_calls)
