"""Which language a text is written in, and the parts of a document in another one than the rest.

A screen reader picks its voice by the language the PDF states. The document states one (`lang`); a
passage in another language needs its own (`lang` on its element), or it is read out with the wrong
pronunciation. Here a passage's language is guessed from its text, for the reviewer to confirm.

The guess counts words that every text in a language is full of ("the", "of", "and"; "der", "und",
"nicht"), and for other alphabets looks at the letters. It is meant to stay silent rather than be
wrong: names, references, formulas and short headings hold few such words, so they give no answer.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

# The most frequent small words of each language. A word can be in several lists: what counts is
# which language explains clearly more of the text than the next one.
_WORDS = {
    "en": "the of and to in is that for it as was with be by on not he his but at are this have "
    "from or had an they which you were her she all their there been if more when will would who "
    "what so can its we our has these than into only other could my do your",
    "fr": "le la les de des du et en un une est que qui dans pour pas sur ne se ce il elle au aux "
    "par plus avec son sa ses sont été être cette ces nous vous ils leur leurs mais ou où comme "
    "tout on si même aussi fait ont était l d qu n s c j y",
    "de": "der die das und in den von zu ist mit sich des dem nicht ein eine einer eines einem "
    "einen auf für im auch als es an werden aus er hat dass sie nach wird bei noch wie um am sind "
    "oder vor zur zum haben nur über so war durch wenn ich wir ihre sein kann man",
    "es": "el la los las de del que y en un una es se no por con para su sus al lo como más pero "
    "sus le ya o este esta estos fue ha son sí porque cuando muy sin sobre también me hasta hay "
    "donde han quien desde todo nos ser era está entre",
    "it": "il lo la i gli le di del della dei degli delle e è un una che in per non con da dal "
    "dalla si sono nel nella al alla ai come più ma anche se questo questa ha o su suo sua loro "
    "essere stato ci dell nell all dall l quando tra",
    "pt": "o a os as de do da dos das e em um uma que não para com por no na nos nas se é mais ao "
    "à como mas foi ou são ser seu sua seus suas pelo pela também ele ela isso este esta quando "
    "muito já entre está até há sem depois",
    "ca": "el la els les de del dels i en un una és que no per amb es al als com més però seva seu "
    "seus aquest aquesta són ha o si també va ser han hi pel per sobre entre quan molt l d s",
    "nl": "de het een en van in is dat op te zijn met voor niet aan er om ook als dan maar bij nog "
    "uit naar door over wordt werd worden heeft hebben had ze zij hij ik je wij deze dit die kan "
    "of tot geen meer zou moet wel haar hun",
    "sv": "och att det i en som på är av för med den till inte har de ett om var jag han men från "
    "vi så kan när man eller hade under sig mot efter hon än detta skulle även också sin vid blir "
    "bara mycket",
    "da": "og at det i en som på er af for med den til ikke har de et om var jeg han men fra vi så "
    "kan når man eller havde under sig mod efter hun end dette skulle også sin ved bliver blev kun "
    "meget hvor hvad",
    "nb": "og at det i en som på er av for med den til ikke har de et om var jeg han men fra vi så "
    "kan når man eller hadde under seg mot etter hun enn dette skulle også sin ved blir ble bare "
    "mye hvor hva",
    "fi": "ja on ei se että oli hän joka mutta kun niin ovat myös tai sen kuin ole olivat jos nyt "
    "vain sekä mukaan hänen ne tämä joita jotka siitä voi vielä jo kanssa mitä minä he ollut "
    "tämän sitä",
    "pl": "i w z na do nie się to jest że o jak za od po ale co przez dla tak są tym jego przy "
    "czy ze który która które oraz ma był być może było tylko jej już jako lub także ich",
    "cs": "a v se na je že s z do o i to k ve pro za by ale si po jako jsou od tak které který "
    "která byl bylo jeho být nebo jen také při podle již až může jsem co však",
    "ro": "și în de la a cu pe nu un o este din că să se care mai pentru sunt au al ale fi sau ca "
    "dar prin lui ei fost după această acest dintre între când foarte lor",
    "hu": "a az és hogy nem is egy ez azt meg csak de már ha volt mint még vagy el kell lehet ezt "
    "nagy minden után van voltak amely ki szerint ezek azonban pedig között",
    "tr": "ve bir bu da de için ile olarak çok daha gibi olan ne en kadar sonra o ama değil var "
    "her ki olduğu ya tarafından ise göre oldu şu ancak hem veya",
    "la": "et in est non ut ad cum quod qui sed ex per quae si a ab de aut esse nec enim atque "
    "autem ac eius sunt hoc id quam etiam quo se quid eorum neque ita haec",
}
_WORD_SETS = {code: frozenset(words.split()) for code, words in _WORDS.items()}

# Letters of one alphabet, and the language to propose for them.
_SCRIPTS = (
    ("Greek", "el"),
    ("Cyrillic", None),  # several languages: _cyrillic
    ("Arabic", None),  # _arabic
    ("Hebrew", "he"),
    ("Devanagari", "hi"),
    ("Bengali", "bn"),
    ("Gurmukhi", "pa"),
    ("Gujarati", "gu"),
    ("Tamil", "ta"),
    ("Telugu", "te"),
    ("Kannada", "kn"),
    ("Malayalam", "ml"),
    ("Thai", "th"),
    ("Armenian", "hy"),
    ("Georgian", "ka"),
    ("Hangul", "ko"),
    ("Hiragana", "ja"),
    ("Katakana", "ja"),
    ("Cjk", "zh"),  # without Japanese kana: _script_language
)
_SCRIPT_OF = {name.upper(): name for name, _ in _SCRIPTS}
_BY_SCRIPT = dict(_SCRIPTS)
_NO_SPACES = {"Hiragana", "Katakana", "Cjk", "Thai"}
_SYMBOLS = {"Greek", "Cyrillic"}  # letters used one by one in formulas

MIN_WORDS = 7  # fewer say too little
MIN_DISTINCT = 3  # different common words, single letters (of a formula) not counted
MIN_SHARE = 0.25  # of the words are common ones; running text has 35 to 55 %
CLEARLY = 1.4  # times as many as in the next language
_CLOSE = {"da", "nb"}
# As many letters of another alphabet, in words, make a passage (not a symbol in a formula).
MIN_LETTERS = 12
MIN_LETTERS_NO_SPACES = 6
# This much recognised text says what a document's language is.
MIN_MAIN = 200

NAMES = {
    "ar": "Arabic", "bn": "Bengali", "bg": "Bulgarian", "ca": "Catalan", "cs": "Czech",
    "da": "Danish", "de": "German", "el": "Greek", "en": "English", "es": "Spanish",
    "fa": "Persian", "fi": "Finnish", "fr": "French", "gu": "Gujarati", "he": "Hebrew",
    "hi": "Hindi", "hu": "Hungarian", "hy": "Armenian", "it": "Italian", "ja": "Japanese",
    "ka": "Georgian", "kn": "Kannada", "ko": "Korean", "la": "Latin", "ml": "Malayalam",
    "nb": "Norwegian", "nl": "Dutch", "pa": "Punjabi", "pl": "Polish", "pt": "Portuguese",
    "ro": "Romanian", "ru": "Russian", "sr": "Serbian", "sv": "Swedish", "ta": "Tamil",
    "te": "Telugu", "th": "Thai", "tr": "Turkish", "uk": "Ukrainian", "ur": "Urdu",
    "vi": "Vietnamese", "zh": "Chinese",
}  # fmt: skip

# A BCP 47 language tag in its common shape: language, then optional script, region or variant
# subtags ("en", "en-US", "zh-Hant-TW", "sr-Latn"). Enough to refuse junk, not a full parser.
_LANG_TAG = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*")
_WORD = re.compile(r"[^\W\d_]+")


def valid_lang(tag: object) -> bool:
    return isinstance(tag, str) and _LANG_TAG.fullmatch(tag) is not None


def primary(tag: str) -> str:
    """The language alone: "en" for en-US. Norwegian has two codes for one language here."""
    code = tag.split("-")[0].lower()
    return "nb" if code == "no" else code


def same_language(a: str, b: str) -> bool:
    """Whether a passage in `a` needs no mark in a document in `b`: the same tag, or the same
    language where one of them names no region."""
    if a.lower() == b.lower():
        return True
    return primary(a) == primary(b) and ("-" not in a or "-" not in b)


def name_of(tag: str) -> str:
    """ "French" for fr, "French (fr-CA)" for fr-CA, the tag itself for a language without a name."""
    name = NAMES.get(primary(tag))
    if name is None:
        return tag
    return f"{name} ({tag})" if "-" in tag else name


def guess(text: str) -> str | None:
    """The language `text` is clearly in ("fr"), or None."""
    words = _WORD.findall(unicodedata.normalize("NFC", text).lower())
    scripts = Counter()
    latin = 0
    for w in words:
        for c in w:
            script = _script(c)
            if script is None:
                latin += 1
            elif len(w) >= 3 or script not in _SYMBOLS:
                scripts[script] += 1
    other = sum(scripts.values())
    if other > latin:
        return _script_language(scripts, text)
    return _latin(words)


def _script(c: str) -> str | None:
    if c < "\u0370":
        return None
    name = unicodedata.name(c, "").split(" ")[0].split("-")[0]
    return _SCRIPT_OF.get(name)


def _script_language(scripts: Counter, text: str) -> str | None:
    script, letters = scripts.most_common(1)[0]
    if letters < (MIN_LETTERS_NO_SPACES if script in _NO_SPACES else MIN_LETTERS):
        return None
    if script == "Cjk" and scripts["Hiragana"] + scripts["Katakana"] >= 2:
        return "ja"
    if script == "Cyrillic":
        return _cyrillic(text.lower())
    if script == "Arabic":
        if any(c in text for c in "ٹڈڑےں"):
            return "ur"
        return "fa" if any(c in text for c in "پچژگ") else "ar"
    return _BY_SCRIPT[script]


def _cyrillic(text: str) -> str | None:
    if any(c in text for c in "іїєґ"):
        # Belarusian has і too, with ў.
        return None if "ў" in text else "uk"
    if any(c in text for c in "ђјљњћџ"):
        return None if any(c in text for c in "ѓќѕ") else "sr"
    if any(c in text for c in "ыэё"):
        return "ru"
    return "bg" if text.count("ъ") >= 2 else None


def _latin(words: list[str]) -> str | None:
    if len(words) < MIN_WORDS:
        return None
    counts = Counter(words)
    hits = sorted(
        (
            (sum(n for w, n in counts.items() if w in known), code)
            for code, known in _WORD_SETS.items()
        ),
        reverse=True,
    )
    (best, code), (second, runner_up) = hits[:2]
    if best > second and {code, runner_up} == _CLOSE:
        second = hits[2][0]  # written so alike that a few words decide
    if best < MIN_SHARE * len(words) or best < CLEARLY * second:
        return None
    if sum(1 for w in counts if len(w) > 1 and w in _WORD_SETS[code]) < MIN_DISTINCT:
        return None
    return code


# --- a document's elements ------------------------------------------------------------------

FLAG = "lang-guessed"


def _text(e: dict) -> str:
    if e["type"] == "L":
        return "\n".join(it.get("text") or "" for it in e.get("items") or [])
    if e["type"] == "Table":
        return "\n".join(c.get("text") or "" for c in e.get("cells") or [])
    return e.get("text") or ""


def chains(elements: list[dict]) -> list[list[int]]:
    """The elements as units with one language: a table or list with its parts on later pages."""
    out: list[list[int]] = []
    last: dict[str, list[int]] = {}
    for i, e in enumerate(elements):
        if e["type"] in ("L", "Table") and e.get("continues") and e["type"] in last:
            last[e["type"]].append(i)
            continue
        out.append([i])
        if e["type"] in ("L", "Table"):
            last[e["type"]] = out[-1]
    return out


def main_language(elements: list[dict]) -> str | None:
    """The language most of the text is in, or None when no language has more than half of it or
    there is too little text to say."""
    letters: Counter[str] = Counter()
    for e in elements:
        text = _text(e)
        if code := guess(text):
            letters[code] += len(text)
    if sum(letters.values()) < MIN_MAIN:
        return None
    code, most = letters.most_common(1)[0]
    return code if most > sum(letters.values()) / 2 else None


def settle_declared(elements: list[dict], lang: str) -> None:
    """Languages an already-tagged PDF states for its elements, in a document in `lang`: the
    document's own needs no mark, and one the text contradicts is flagged. Mutates elements."""
    for e in elements:
        if "lang" not in e or any(f["code"] == FLAG for f in e.get("review") or []):
            continue
        if same_language(e["lang"], lang):
            del e["lang"]
            continue
        code = guess(_text(e))
        if code is not None and code != primary(e["lang"]):
            e.setdefault("review", []).append(
                {
                    "code": "lang-differs",
                    "level": "confirm",
                    "message": f"Reads as {name_of(code)}, marked as {name_of(e['lang'])}. The mark "
                    "comes from the original's tags. Check which one is right.",
                }
            )


def propose_languages(elements: list[dict], lang: str) -> None:
    """Give each passage that is clearly in another language than the document's (`lang`) its own
    `lang`, with a flag for the reviewer to confirm. One that has a `lang` keeps it. Mutates
    elements.

    Nothing is proposed when the document's language is not the one most of the text is in: then
    the document's language is what needs a look."""
    main = main_language(elements)
    if main is not None and main != primary(lang):
        return
    for chain in chains(elements):
        parts = [elements[i] for i in chain]
        if any("lang" in e for e in parts) or parts[0].get("role") == "Code":
            continue
        code = guess("\n".join(_text(e) for e in parts))
        if code is None or code == primary(lang):
            continue
        for e in parts:
            e["lang"] = code
        parts[0].setdefault("review", []).append(
            {
                "code": FLAG,
                "level": "confirm",
                "message": f"Reads as {name_of(code)}. A screen reader is told to pronounce it "
                "that way, not in the document's language. Check that it is right.",
            }
        )
