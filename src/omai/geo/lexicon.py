"""Multilingual word lists used by the geometric reader.

Data only. Every entry is lowercase and accent-folded (see :func:`fold`); matching always folds the input first.
The reader relies on geometry and character classes; these lists only recognise table-header rows, whose words
are document metadata, never clinical values. Languages: English, Italian, French, Spanish, German, Portuguese.
"""

from __future__ import annotations

import unicodedata


def fold(text: str) -> str:
    """Casefold and strip accents (NFKD, combining marks removed), collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


#: Column-header words that appear where a result value would be (the "value" token of a header row).
HEADER_VALUE_WORDS = frozenset({
    # Italian
    "risultati", "risultato", "esame", "analisi", "valore", "valori", "misura", "unita", "esito", "esiti",
    # English
    "result", "results", "value", "values", "unit", "units", "measurement", "finding", "findings", "outcome",
    "flag", "reference",
    # French
    "resultat", "resultats", "valeur", "valeurs", "unite", "unites",
    # Spanish / Portuguese
    "resultado", "resultados", "valor", "valores", "unidad", "unidades", "unidade",
    # German
    "ergebnis", "ergebnisse", "wert", "werte", "messwert", "einheit", "einheiten", "befund",
})

#: Column-header words that appear in the analyte-name column of a header row.
HEADER_NAME_WORDS = frozenset({
    # Italian
    "esame", "esami", "analisi", "parametro", "parametri", "prova", "determinazione", "test",
    # English
    "tests", "analyte", "analytes", "analysis", "exam", "examination", "parameter", "parameters",
    "investigation", "assay",
    # French
    "examen", "examens", "analyse", "analyses", "parametre", "parametres",
    # Spanish / Portuguese
    "prueba", "pruebas", "determinacion", "exame", "exames", "analise", "analises",
    # German
    "untersuchung", "untersuchungen", "analyt",
})


def is_header_value_word(text: str) -> bool:
    return fold(text) in HEADER_VALUE_WORDS


def is_header_name(text: str) -> bool:
    """True when the whole analyte-column text is a header label (e.g. "Test", "Esame", "Analyte name")."""
    words = fold(text).replace(":", " ").split()
    return bool(words) and words[0] in HEADER_NAME_WORDS and len(words) <= 3


#: Column-header words of historical / previous-result columns (cumulative reports). Tokens printed under such
#: a header are earlier measurements, never the current result or the reference range.
HISTORICAL_HEADER_WORDS = frozenset({
    # English
    "previous", "prior", "prev", "prev.", "last", "earlier", "history", "historical", "cumulative",
    # Italian
    "precedente", "precedenti", "prec", "prec.", "storico", "storici", "pregresso", "pregressi", "ultimo",
    # French
    "precedent", "anterieur", "anterieure", "antecedent",
    # Spanish / Portuguese
    "anterior", "anteriores", "previo", "previa",
    # German
    "vorwert", "vorwerte", "vorbefund", "vorherig", "vorheriger", "fruher", "frueher",
})

#: Short printed results that are not numbers (semi-quantitative and qualitative abbreviations).
SHORT_RESULT_TOKENS = frozenset({
    "+", "++", "+++", "++++", "+/-", "-", "1+", "2+", "3+", "4+", "neg", "neg.", "pos", "pos.", "nd", "n.d.",
    "nr", "n.r.", "tr", "tr.", "trace", "nil", "abs", "ass",
})


def is_historical_header(text: str) -> bool:
    return fold(text).strip(":()") in HISTORICAL_HEADER_WORDS


def is_short_result(text: str) -> bool:
    return fold(text) in SHORT_RESULT_TOKENS
