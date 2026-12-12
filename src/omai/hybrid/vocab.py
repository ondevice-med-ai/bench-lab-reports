"""Multilingual vocabulary and character grammars used by geo-map-1 and checks-1.

Data and pure functions only. Entries are accent-folded and lowercase (``omai.geo.lexicon.fold``). Languages:
English, Italian, French, Spanish, German, Portuguese. Nothing here describes a specific laboratory, layout or
dataset; the grammars accept the common printed forms of values, units and reference ranges.
"""

from __future__ import annotations

import re

from ..geo.lexicon import fold

# ---------------------------------------------------------------- abnormal-value markers (flag column)

#: Standalone symbols printed next to a value to mark it abnormal.
FLAG_SYMBOLS = frozenset({"*", "**", "***", "↑", "↓", "⇑", "⇓", "▲", "▼", "!", "!!", "(*)", "h", "l", "hh", "ll",
                          "(h)", "(l)", "+h", "-l"})
#: Words printed as a flag ("High", "Alto"...), accent-folded.
FLAG_WORDS = frozenset({
    "high", "low", "abnormal", "critical", "crit",
    "alto", "alta", "basso", "bassa", "elevato", "elevata", "anomalo", "anomala", "critico", "critica",
    "haut", "haute", "bas", "basse", "anormal", "anormale", "critique",
    "bajo", "baja", "elevado", "elevada", "hoch", "niedrig", "erhoht", "erniedrigt", "auffallig", "kritisch",
    "baixo", "baixa",
})
#: Single-letter abnormal codes (HL7 style: A = abnormal, AA = critically abnormal). Ambiguous with words in some
#: languages, so they are recognised only at the start of the reference-range cell (see mapper/checks).
ABNORMAL_CODES = frozenset({"a", "aa"})
#: Characters of graphical position indicators ("< * >", "* < >", "< > *").
INDICATOR_CHARS = frozenset({"<", ">", "*"})
COMPARATORS = ("<=", ">=", "≤", "≥", "<", ">")


def is_flag_token(tok: str) -> bool:
    t = fold(tok)
    return t in FLAG_SYMBOLS or t in FLAG_WORDS


def is_flag_text(text: str) -> bool:
    """A printed flag: every token is a flag symbol/word, possibly wrapped in ``* ! ( ) + -`` or made only of
    indicator characters (``< * >``)."""
    toks = text.split()
    if not toks:
        return False
    if len(toks) == 1 and toks[0] in ("<", ">", "<=", ">=", "≤", "≥"):
        return False                      # a lone comparator is not a flag
    if len(toks) == 1 and fold(toks[0]) in ABNORMAL_CODES:
        return True
    for tok in toks:
        if all(ch in INDICATOR_CHARS for ch in tok) or is_flag_token(tok):
            continue
        core = fold(tok).strip("*!()+-")
        if core and (core in FLAG_SYMBOLS or core in FLAG_WORDS):
            continue
        return False
    return True


# ---------------------------------------------------------------- qualitative results and ranges

QUALITATIVE = frozenset({
    # English
    "negative", "positive", "absent", "present", "normal", "abnormal", "trace", "traces", "clear", "cloudy",
    "turbid", "hazy", "yellow", "straw", "amber", "pale", "dark", "light", "red", "brown", "orange", "colorless",
    "colourless", "none", "nil", "rare", "few", "many", "moderate", "numerous", "occasional", "not", "detected",
    "nonreactive", "reactive", "non-reactive", "equivocal", "indeterminate", "borderline", "seen", "small",
    "large", "slightly",
    # Italian
    "negativo", "negativa", "negativi", "positivo", "positiva", "positivi", "assente", "assenti", "presente",
    "presenti", "normale", "normali", "traccia", "tracce", "limpido", "limpida", "torbido", "torbida",
    "opalescente", "giallo", "gialla", "paglierino", "paglia", "ambra", "ambrato", "chiaro", "scuro", "rosso",
    "rari", "scarsi", "scarse", "numerosi", "numerose", "alcuni", "alcune", "discreti", "discrete",
    "non", "rilevabile", "rilevabili", "rilevato", "assenza", "presenza", "reattivo", "dubbio", "nessuno",
    "qualche", "molti", "frequenti",
    # French
    "negatif", "positif", "absente", "limpide", "trouble", "jaune", "clair", "fonce",
    "rares", "nombreux", "quelques",
    # Spanish / Portuguese
    "ausente", "ausentes", "trazas", "claro", "turbio", "amarillo", "escasos", "abundantes", "algunos",
    "tracos", "turvo", "amarelo", "raros", "alguns",
    # German
    "negativ", "positiv", "nachweisbar", "nicht", "vorhanden", "spuren", "klar", "trub", "gelb", "vereinzelt",
    "reichlich", "keine",
})
#: Abbreviations of "not determined / not detectable / not performed" and similar placeholders.
QUALITATIVE_ABBREV = frozenset({"n.d.", "nd", "n.r.", "nr", "n.v.", "neg", "neg.", "pos", "pos.", "n/a", "na",
                                "assente.", "non eseguito", "-", "+", "++", "+++", "++++", "+/-", "1+", "2+", "3+",
                                "4+"})

#: Words connecting the bounds of a range or introducing a one-sided bound.
RANGE_WORDS = frozenset({
    "da", "a", "fino", "inferiore", "superiore", "minore", "maggiore", "di", "ad", "uguale", "oltre", "sotto",
    "from", "to", "up", "less", "greater", "than", "below", "above", "under", "over", "or", "equal",
    "de", "à", "jusqu'a", "inferieur", "superieur", "hasta", "menor", "mayor", "que", "ate", "menos",
    "von", "bis", "unter", "uber", "kleiner", "grosser", "als",
})
CONNECTOR_START = frozenset({"da", "from", "de", "von"})
CONNECTOR_MID = frozenset({"a", "to", "à", "bis", "ate", "hasta", "-"})

# ---------------------------------------------------------------- footer / legal / free-text cues

NON_RESULT_CUES = frozenset({
    "page", "pagina", "pag", "seite", "pagine", "document", "documento", "dokument", "report", "referto",
    "rapport", "informe", "relatorio", "befund", "signed", "signature", "firmato", "firma", "firmado", "signe",
    "unterschrift", "digitally", "digitalmente", "electronically", "elettronicamente", "validated", "validato",
    "validata", "director", "direttore", "directeur", "responsible", "responsabile", "accredited", "accreditato",
    "accreditation", "accreditamento", "certificate", "certificato", "printed", "stampato", "interpreted",
    "interpretare", "interpretati", "interpretation", "attachment", "allegato", "allegati", "privacy", "legge",
    "decreto", "law", "copy", "copia", "supersedes", "sostituisce", "disclaimer", "avvertenza", "avvertenze",
    "telephone", "telefono", "tel", "fax", "email", "e-mail", "www", "http", "https", "via", "street",
})

# ---------------------------------------------------------------- grammars

NUM = r"[+-]?\d+(?:[.,]\d+)*"
_NUM_RE = re.compile(rf"^{NUM}$")
_VALUE_RE = re.compile(rf"^(?:<=|>=|≤|≥|<|>)?\s*{NUM}$")
_RATIO_RE = re.compile(rf"^{NUM}\s*[:/]\s*{NUM}$")
_RANGE_NUMERIC_RE = re.compile(rf"^\(?\s*{NUM}\s*[-–−]\s*{NUM}\s*\)?$")
_RANGE_ONESIDED_RE = re.compile(rf"^\(?\s*(?:<=|>=|≤|≥|<|>|=<|=>)\s*{NUM}\s*\)?$")
_UNIT_TOKEN_RE = re.compile(r"^[\w%‰°µμ/^.*·×x()\[\]²³⁹⁶'’,+-]+$", re.UNICODE)
#: Words that may legitimately appear as (part of) a unit although they are long or alphabetic.
UNIT_WORDS = frozenset({"ratio", "index", "indice", "sec", "secondi", "seconds", "sek", "min", "units", "unita",
                        "cellule", "cells", "cellules", "zellen", "copie", "copies", "kopien", "titolo", "titre",
                        "titer", "campo", "field", "hpf", "lpf", "g/l", "%", "mm/h", "mm/1h", "ui", "iu", "ul",
                        "elementi", "ery", "leu", "gpt", "giorni", "days", "anni", "years", "ore", "hours"})


def is_number(tok: str) -> bool:
    return bool(_NUM_RE.match(tok.strip()))


def is_qualitative(text: str) -> bool:
    """True when every word of ``text`` is a qualitative term (or the whole text is a known abbreviation)."""
    t = fold(text)
    if not t:
        return False
    if t in QUALITATIVE_ABBREV:
        return True
    words = [w.strip(".,;()") for w in re.split(r"[\s/]+", t) if w.strip(".,;()")]
    return bool(words) and all(w in QUALITATIVE or w in QUALITATIVE_ABBREV for w in words)


def has_qualitative_word(text: str) -> bool:
    words = [w.strip(".,;()") for w in re.split(r"[\s/]+", fold(text))]
    return any(w in QUALITATIVE and len(w) > 2 for w in words)


def is_valid_value(text: str | None) -> bool:
    if text is None or not text.strip():
        return False
    t = text.strip()
    return bool(_VALUE_RE.match(t) or _RATIO_RE.match(t) or is_qualitative(t))


#: Qualitative words that modify the next word ("Dark Yellow", "Not Detected", "Slightly Cloudy") and words that
#: modify the previous one ("giallo scuro", "jaune fonce"): a value ending / a next cell starting with one of
#: them means a qualitative phrase was split across two cells.
MODIFIERS_BEFORE = frozenset({"dark", "light", "pale", "slightly", "very", "not", "non", "nicht", "kein", "no",
                              "faintly", "moderately", "leggermente", "molto", "tres", "muy", "sehr"})
MODIFIERS_AFTER = frozenset({"scuro", "scura", "chiaro", "chiara", "pallido", "pallida", "fonce", "foncee",
                             "pale", "oscuro", "oscura", "claro", "clara", "dunkel", "hell", "rilevato",
                             "rilevabile", "detected", "detectable", "rilevata"})
#: Words that start a one-sided bound ("fino a 40", "less than 5", "< 5"); "from"/"to" alone do not.
ONE_SIDED_WORDS = frozenset({"fino", "inferiore", "superiore", "minore", "maggiore", "oltre", "sotto", "up",
                             "less", "greater", "below", "above", "under", "over", "jusqu'a", "inferieur",
                             "superieur", "hasta", "menor", "mayor", "ate", "menos", "unter", "uber", "kleiner",
                             "grosser"})


def qualitative_split(value: str, next_cell: str | None) -> bool:
    if not value or not next_cell:
        return False
    v_words, n_words = fold(value).split(), fold(next_cell).split()
    if not v_words or not n_words:
        return False
    if v_words[-1] in MODIFIERS_BEFORE and (n_words[0] in QUALITATIVE or n_words[0] in MODIFIERS_AFTER):
        return True
    return is_qualitative(value) and n_words[0] in MODIFIERS_AFTER


def is_valid_range(text: str) -> bool:
    """Grammar of a single printed reference range (numeric, one-sided, worded, or qualitative)."""
    t = " ".join(text.split())
    if _RANGE_NUMERIC_RE.match(t) or _RANGE_ONESIDED_RE.match(t) or is_qualitative(t):
        return True
    words = fold(t).strip("()").split()
    if not words:
        return False
    # Worded forms: "da 1,8 a 8", "from 2 to 7", "fino a 40", "inferiore a 5", "less than 5", "< 5"...
    nums = [w for w in words if _NUM_RE.match(w)]
    others = [w for w in words if not _NUM_RE.match(w)]
    if 1 <= len(nums) <= 2 and others and all(w in RANGE_WORDS or w in COMPARATORS for w in others):
        if _NUM_RE.match(words[-1]) is None and words[-1] not in ("()",):
            return False                  # a bound must end the range ("135 to", "below 5 to" are truncated)
        if len(nums) == 2:
            return words[0] in CONNECTOR_START and any(w in CONNECTOR_MID for w in others)
        return any(w in ONE_SIDED_WORDS or w in COMPARATORS for w in others)   # "from 135" is truncated
    return False


def unit_problems(unit: str) -> list[str]:
    """Reasons why a printed unit does not look like a unit (empty list = plausible unit)."""
    probs = []
    toks = unit.split()
    if len(toks) > 3:
        probs.append("too_many_tokens")
    for tok in toks:
        f = fold(tok)
        if f in RANGE_WORDS and f not in UNIT_WORDS and len(f) <= 3 and not any(ch.isdigit() for ch in f):
            probs.append("connector_word")
        elif is_number(tok):
            probs.append("number_in_unit")
        elif has_qualitative_word(tok) and f not in UNIT_WORDS:
            probs.append("qualitative_word")
        elif not _UNIT_TOKEN_RE.match(tok):
            probs.append("unexpected_characters")
        else:
            alpha_runs = re.findall(r"[^\W\d_]+", tok)
            if any(len(r) > 6 and fold(r) not in UNIT_WORDS for r in alpha_runs):
                probs.append("long_word")
    return probs


def looks_like_unit(text: str) -> bool:
    t = text.strip()
    return bool(t) and not is_number(t) and not unit_problems(t) and ("/" in t or "%" in t or "^" in t
                                                                     or fold(t) in UNIT_WORDS)
