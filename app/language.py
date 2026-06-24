"""
Detects whether the incoming message is Albanian or English.

langdetect is good but not perfect on very short strings (e.g. "po", "ok"),
so we layer a small Albanian keyword/diacritic heuristic on top as a fallback —
this matters a lot for short booking replies like "po", "jo", "5 vete".
"""
from langdetect import detect, DetectorFactory, LangDetectException

DetectorFactory.seed = 0  # deterministic results

# Common Albanian words/diacritics that show up even in short messages
ALBANIAN_SIGNALS = {
    "po", "jo", "dua", "rezervim", "rezervo", "dhome", "dhomë", "sot", "nesër",
    "neser", "javë", "jave", "orë", "ore", "njerëz", "njerez", "vetë", "vete",
    "disponueshme", "lirë", "lire", "zënë", "zene", "faleminderit", "ditë", "dite",
    "muaj", "mund", "doreshme", "a keni", "sa kushton", "cmimi", "çmimi"
}
ALBANIAN_CHARS = set("ëçË Ç".replace(" ", ""))


def detect_language(text: str) -> str:
    """
    Returns 'sq' (Albanian) or 'en' (English).
    Defaults to 'en' if detection is inconclusive.
    """
    if not text or not text.strip():
        return "en"

    cleaned = text.strip().lower()

    # Fast path: Albanian-specific characters are a strong signal
    if any(ch in ALBANIAN_CHARS for ch in text):
        return "sq"

    # Fast path: known short Albanian words/phrases
    words = set(cleaned.replace("?", "").replace(",", "").split())
    if words & ALBANIAN_SIGNALS:
        return "sq"

    # Fallback: statistical detection for longer text
    try:
        lang = detect(cleaned)
        return "sq" if lang == "sq" else "en"
    except LangDetectException:
        return "en"
