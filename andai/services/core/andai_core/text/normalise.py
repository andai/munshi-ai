"""Normaliser: Devanagari and Urdu (Arabic script) → Roman Hinglish, the script tag, and the search
fold.

Pure and deterministic: mapping tables plus the schwa rules, no network, no model, no randomness.
The rules and the limits are listed in this package's README.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

ScriptTag = Literal["latn", "deva", "mixed", "other"]

# ─── the mapping table ────────────────────────────────────────────────────────────────────────────

NUKTA = "़"
VIRAMA = "्"
ANUSVARA = "ं"
CHANDRABINDU = "ँ"
VISARGA = "ः"

# Consonants. Nukta forms map to the one plain letter Hinglish writers use for them.
CONSONANTS: dict[str, str] = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "ळ": "l", "ऩ": "n", "ऱ": "r", "ऴ": "l",
}  # fmt: skip
NUKTA_CONSONANTS: dict[str, str] = {
    "क": "k", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "dh", "फ": "f", "य": "y",
}  # fmt: skip
# The precomposed nukta letters are composition exclusions: spell them as base + nukta.
PRECOMPOSED_NUKTA: dict[str, str] = {
    "क़": "क", "ख़": "ख", "ग़": "ग", "ज़": "ज",
    "ड़": "ड", "ढ़": "ढ", "फ़": "फ", "य़": "य",
}  # fmt: skip

# Vowels, as an independent letter and as a matra. "aa", "ii", "uu" are the long vowels whose
# spelling depends on position (see `_vowel_roman`).
INDEPENDENT_VOWELS: dict[str, str] = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ii", "उ": "u", "ऊ": "uu", "ऋ": "ri", "ॠ": "ri",
    "ऌ": "li", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऍ": "e", "ऑ": "o", "ऎ": "e", "ऒ": "o",
    "ॲ": "e",
}  # fmt: skip
MATRAS: dict[str, str] = {
    "ा": "aa", "ि": "i", "ी": "ii", "ु": "u", "ू": "uu",
    "ृ": "ri", "ॄ": "ri", "ॢ": "li", "ॣ": "li",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ॅ": "e", "ॉ": "o", "ॆ": "e", "ॊ": "o",
    "ॕ": "e", "ॖ": "u", "ॗ": "uu",
}  # fmt: skip
LONG = {"aa": ("aa", "a"), "ii": ("ee", "i"), "uu": ("oo", "u")}  # (medial, word-final)

DIGITS = {chr(0x0966 + i): str(i) for i in range(10)}
PUNCTUATION = {"।": ".", "॥": ".", "॰": "."}

# Unaspirated stop → its aspirated pair, for geminates (च्छ → cchh, द्ध → ddh).
ASPIRATE = {
    "क": "ख", "ग": "घ", "च": "छ", "ज": "झ", "ट": "ठ", "ड": "ढ", "त": "थ", "द": "ध", "प": "फ",
    "ब": "भ",
}  # fmt: skip
LABIALS = {"प", "फ", "ब", "भ", "म"}
KEEPS_FINAL_SCHWA = {"य", "र", "व"}  # a word-final conjunct ending in one of these keeps its `a`

# Whole words whose rule output is not the spelling Hinglish writers use. Keep this list short.
EXCEPTIONS: dict[str, str] = {"में": "mein"}

IGNORED = {"‌", "‍", "ऽ", "॑", "॒", "॓", "॔", "ॱ"}

_DEVA_WORD = re.compile(r"[ऀ-ॣॲ-ॿ][ऀ-ॣॱ-ॿ‌‍]*")
_DEVA_OTHER = re.compile(r"[।-॰]")


# ─── canonical ────────────────────────────────────────────────────────────────────────────────────


@dataclass
class _Akshara:
    """One syllable: a consonant cluster (empty for an independent vowel), its vowel and a coda."""

    consonants: list[tuple[str, bool]] = field(default_factory=list)  # (letter, has nukta)
    vowel: str | None = None  # roman key; "a" = the inherent vowel; None = explicit virama
    inherent: bool = False
    independent: bool = False
    coda: list[str] = field(default_factory=list)  # anusvara / chandrabindu / visarga, in order
    dropped: bool = False  # inherent vowel removed by the schwa rules


def _parse(word: str) -> list[_Akshara]:
    chars = [PRECOMPOSED_NUKTA.get(c, c) + (NUKTA if c in PRECOMPOSED_NUKTA else "") for c in word]
    flat = [c for c in "".join(chars) if c not in IGNORED]
    out: list[_Akshara] = []
    current: _Akshara | None = None
    pending_cluster: list[tuple[str, bool]] = []
    i = 0
    while i < len(flat):
        c = flat[i]
        if c in CONSONANTS:
            nukta = i + 1 < len(flat) and flat[i + 1] == NUKTA
            i += 2 if nukta else 1
            pending_cluster.append((c, nukta))
            if i < len(flat) and flat[i] == VIRAMA:
                i += 1
                if i < len(flat) and flat[i] in CONSONANTS:
                    continue  # conjunct: the next consonant joins this cluster
                current = _Akshara(consonants=pending_cluster, vowel=None)
                out.append(current)
                pending_cluster = []
                continue
            if i < len(flat) and flat[i] in MATRAS:
                current = _Akshara(consonants=pending_cluster, vowel=MATRAS[flat[i]])
                i += 1
            else:
                current = _Akshara(consonants=pending_cluster, vowel="a", inherent=True)
            out.append(current)
            pending_cluster = []
            continue
        if c in INDEPENDENT_VOWELS:
            current = _Akshara(vowel=INDEPENDENT_VOWELS[c], independent=True)
            out.append(current)
        elif c in (ANUSVARA, CHANDRABINDU, VISARGA):
            if current is None:
                current = _Akshara(vowel="a", independent=True)
                out.append(current)
            current.coda.append(c)
        elif c == "ॐ":
            current = _Akshara(vowel="om", independent=True)
            out.append(current)
        # anything else (a stray nukta, virama or matra) carries no sound of its own
        i += 1
    if pending_cluster:
        out.append(_Akshara(consonants=pending_cluster, vowel=None))
    return out


def _apply_schwa_rules(syllables: list[_Akshara]) -> None:
    last = syllables[-1]
    if len(syllables) > 1 and last.inherent and not last.coda:
        cluster_end = last.consonants[-1][0] if last.consonants else ""
        if not (len(last.consonants) > 1 and cluster_end in KEEPS_FINAL_SCHWA):
            last.dropped = True
    # Medial: V C a C V → V C C V, scanned right to left so each deletion sees the one after it.
    # The letter after must be a single consonant: before a conjunct the `a` stays, since
    # deleting it would make a cluster of three (कुलकर्णी → kulkarni, not kulakrni).
    for k in range(len(syllables) - 2, 0, -1):
        s = syllables[k]
        if not s.inherent or s.dropped or s.coda or len(s.consonants) != 1:
            continue
        prev, nxt = syllables[k - 1], syllables[k + 1]
        prev_voiced = prev.vowel is not None and not prev.dropped
        next_cv = len(nxt.consonants) == 1 and nxt.vowel is not None and not nxt.dropped
        if prev_voiced and next_cv:
            s.dropped = True


def _consonant_roman(letter: str, nukta: bool) -> str:
    if nukta and letter in NUKTA_CONSONANTS:
        return NUKTA_CONSONANTS[letter]
    return CONSONANTS[letter]


def _cluster_roman(cluster: list[tuple[str, bool]]) -> str:
    parts: list[str] = []
    for j, (letter, nukta) in enumerate(cluster):
        roman = _consonant_roman(letter, nukta)
        if j + 1 < len(cluster) and not nukta:
            following = cluster[j + 1][0]
            if following == letter or following == ASPIRATE.get(letter):
                roman = roman[0]  # geminate: च्च → cch, च्छ → cchh
        parts.append(roman)
    return "".join(parts)


def _first_consonant(syllables: list[_Akshara], k: int) -> str | None:
    if k + 1 < len(syllables) and syllables[k + 1].consonants:
        return syllables[k + 1].consonants[0][0]
    return None


def _vowel_roman(syllables: list[_Akshara], k: int) -> str:
    s = syllables[k]
    if s.vowel is None or s.dropped:
        return ""
    vowel = s.vowel
    if vowel in LONG:
        medial, final = LONG[vowel]
        is_last = k == len(syllables) - 1
        lone_vowel = len(syllables) == 1 and not s.consonants
        nasal_only = all(c in (ANUSVARA, CHANDRABINDU) for c in s.coda)
        shorten = is_last and not lone_vowel and (not s.coda or (vowel == "ii" and nasal_only))
        vowel = final if shorten else medial
    if s.independent and vowel in ("e", "ai") and k > 0:
        before = syllables[k - 1]
        if before.vowel in ("a", "aa", "i", "ii") and not before.dropped and not before.coda:
            vowel = "y" + vowel  # glide: लिए → liye, गए → gaye
    return vowel


def _coda_roman(syllables: list[_Akshara], k: int) -> str:
    out = []
    for c in syllables[k].coda:
        if c == VISARGA:
            out.append("h")
        elif c == ANUSVARA and _first_consonant(syllables, k) in LABIALS:
            out.append("m")
        else:
            out.append("n")
    return "".join(out)


def _word(word: str) -> str:
    if word in EXCEPTIONS:
        return EXCEPTIONS[word]
    syllables = _parse(word)
    if not syllables:
        return ""
    _apply_schwa_rules(syllables)
    return "".join(
        _cluster_roman(s.consonants) + _vowel_roman(syllables, k) + _coda_roman(syllables, k)
        for k, s in enumerate(syllables)
    )


# ─── Urdu (Arabic script) ─────────────────────────────────────────────────────────────────────────
#
# An Urdu word is read into the same syllables as a Devanagari one: each consonant becomes its
# Devanagari letter (nukta for the Perso-Arabic sounds), vowel letters become matras or
# independent vowels, and an unwritten short vowel becomes the inherent `a`. The schwa, long-vowel,
# nasal and glide rules above then spell it, so Urdu and Devanagari forms of a word come out alike.

URDU_CONSONANTS: dict[str, tuple[str, bool]] = {
    "ب": ("ब", False), "پ": ("प", False), "ت": ("त", False), "ٹ": ("ट", False),
    "ث": ("स", False), "ج": ("ज", False), "چ": ("च", False), "ح": ("ह", False),
    "خ": ("ख", True), "د": ("द", False), "ڈ": ("ड", False), "ذ": ("ज", True),
    "ر": ("र", False), "ڑ": ("ड", True), "ز": ("ज", True), "ژ": ("ज", True),
    "س": ("स", False), "ش": ("श", False), "ص": ("स", False), "ض": ("ज", True),
    "ط": ("त", False), "ظ": ("ज", True), "غ": ("ग", True), "ف": ("फ", True),
    "ق": ("क", True), "ک": ("क", False), "ك": ("क", False), "گ": ("ग", False),
    "ل": ("ल", False), "م": ("म", False), "ن": ("न", False),
    "ہ": ("ह", False), "ه": ("ह", False), "ۂ": ("ह", False), "ھ": ("ह", False),
    "ة": ("त", False), "ۃ": ("त", False),
    "و": ("व", False), "ی": ("य", False), "ي": ("य", False), "ى": ("य", False),
}  # fmt: skip
ALIFS = frozenset("اأإٱ")
AIN = "ع"
ALIF_MADDA = "آ"
WAW = "و"
YE = frozenset("یيى")
BARI_YE = "ے"
HAMZA_YE, HAMZA_WAW, HAMZA_BARI_YE = "ئ", "ؤ", "ۓ"
HAMZA = "ء"
DO_CHASHMI = "ھ"
HE = frozenset("ہهۂ")
NOON = "ن"
NOON_GHUNNA = "ں"
ZABAR, ZER, PESH = "\u064e", "\u0650", "\u064f"
SUKUN, SHADDA, SUPERSCRIPT_ALIF = "\u0652", "\u0651", "\u0670"
TANWEEN = frozenset("\u064b\u064c\u064d")
URDU_MARKS = frozenset({ZABAR, ZER, PESH, SUKUN, SHADDA, SUPERSCRIPT_ALIF, *TANWEEN})
# Tatweel, joiners, hamza and madda marks, Quranic and honorific signs carry no sound of their own.
URDU_IGNORED = frozenset(
    ["\u0640", "\u200c", "\u200d", "\u0653", "\u0654", "\u0655"]
    + [chr(o) for o in range(0x0656, 0x0660)]
    + [chr(o) for o in range(0x0610, 0x061B)]
    + [chr(o) for o in range(0x06D6, 0x06EE)]
)
# Vowel letters a waw or ye glides into (hamza letters keep the vowels apart instead).
GLIDE_TARGETS = frozenset({*ALIFS, AIN, ALIF_MADDA, WAW, BARI_YE, *YE})
URDU_KNOWN = frozenset(
    {*URDU_CONSONANTS, *GLIDE_TARGETS, HAMZA_YE, HAMZA_WAW, HAMZA_BARI_YE, HAMZA, NOON_GHUNNA}
    | URDU_MARKS
    | URDU_IGNORED
)
URDU_DIGITS = {chr(base + i): str(i) for base in (0x0660, 0x06F0) for i in range(10)}
URDU_PUNCTUATION = {"۔": ".", "،": ",", "؟": "?", "؛": ";", "٪": "%", "٫": ".", "٬": ","}

# Frequent words whose unwritten short vowels the rules cannot guess, spelt by their Devanagari form
# so both scripts meet. Keep this list short.
URDU_EXCEPTIONS: dict[str, str] = {
    "ہے": "है", "ہیں": "हैं", "میں": "में", "کیا": "क्या", "کیوں": "क्यों", "کہ": "कि",
    "نہ": "न", "تم": "तुम", "ہوں": "हूँ", "مجھے": "मुझे", "تمہیں": "तुम्हें", "کچھ": "कुछ",
    "بہت": "बहुत", "لیکن": "लेकिन", "پھر": "फिर",
}  # fmt: skip

_ARABIC_LETTERS = (
    "\u0621-\u063a\u0641-\u064a\u066e\u066f\u0671-\u06d3\u06d5\u06ee\u06ef\u06fa-\u06fc\u06ff"
)
_ARABIC_EXTRA = "\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufefc"
_ARABIC_WORD = re.compile(
    f"[{_ARABIC_LETTERS}{_ARABIC_EXTRA}]"
    f"[{_ARABIC_LETTERS}{_ARABIC_EXTRA}\u0610-\u061a\u0640-\u065f\u0670\u06d6-\u06ed\u200c\u200d]*"
)
# Digits, punctuation, and marks left over with no letter to sit on (dropped).
_ARABIC_OTHER = re.compile(
    "[\u060c\u061b\u061f\u0660-\u066c\u06d4\u06f0-\u06f9\u064b-\u065f\u0670]"
)


# The vowel a hamza-ye stands for, by the letter after it (it absorbs that letter).
HAMZA_YE_VOWELS: dict[str, str] = {
    BARI_YE: "e",
    WAW: "o",
    ALIF_MADDA: "aa",
    **dict.fromkeys(YE, "ii"),
    **dict.fromkeys(ALIFS, "aa"),
}


class _UrduReader:
    """Reads one run of known Urdu letters into syllables, left to right."""

    def __init__(self, chars: list[str]) -> None:
        self.chars = chars
        self.n = len(chars)
        self.letters = [k for k, c in enumerate(chars) if c not in URDU_MARKS]
        self.out: list[_Akshara] = []

    def at(self, j: int) -> str:
        return self.chars[j] if j < self.n else ""

    def marks(self, j: int) -> tuple[set[str], int]:
        """The marks from position `j` on, and the index after them."""
        found: set[str] = set()
        while j < self.n and self.chars[j] in URDU_MARKS:
            found.add(self.chars[j])
            j += 1
        return found, j

    def glides(self, j: int) -> bool:
        """The letter after `j` (marks skipped) is a vowel letter that a waw or ye glides into."""
        _, k = self.marks(j + 1)
        return self.at(k) in GLIDE_TARGETS

    def independent(self, vowel: str) -> None:
        self.out.append(_Akshara(vowel=vowel, independent=True))

    def read(self) -> list[_Akshara]:
        i = 0
        while i < self.n:
            i = self.step(i)
        return self.out

    def step(self, i: int) -> int:
        c = self.chars[i]
        if c in URDU_MARKS:
            if c in TANWEEN and self.out:
                self.out[-1].coda.append(ANUSVARA)
            return i + 1
        if c == HAMZA:
            return i + 1
        if c == NOON_GHUNNA:
            if not self.out:
                self.independent("a")
            self.out[-1].coda.append(CHANDRABINDU)
            return i + 1
        if c == ALIF_MADDA:
            self.independent("aa")
            return i + 1
        if c in ALIFS or c == AIN:
            return self.alif(i)
        if c == HAMZA_YE:
            nxt = self.at(i + 1)
            self.independent(HAMZA_YE_VOWELS.get(nxt, "i"))
            return i + 2 if nxt in HAMZA_YE_VOWELS else i + 1
        if c == HAMZA_WAW:
            self.independent("o")
            return i + 1
        if c in (BARI_YE, HAMZA_BARI_YE):
            self.independent("e")
            return i + 1
        if (c == WAW or c in YE) and i > 0 and not self.glides(i):
            self.independent("o" if c == WAW else "ii")  # after a vowel and before no vowel
            return i + 1
        return self.consonant(i)

    def alif(self, i: int) -> int:
        """An alif or ain that no consonant took as its vowel."""
        c = self.chars[i]
        found, j = self.marks(i + 1)
        if i > 0:  # after a vowel: an alif is a long a, an ain is silent
            if c != AIN:
                self.independent("aa")
            return j
        nxt = self.at(j)
        if nxt == WAW and not self.glides(j):
            self.independent("uu" if PESH in found else "au")
            return j + 1
        if nxt in YE and not self.glides(j):
            self.independent("ii" if ZER in found else "ai" if ZABAR in found else "e")
            return j + 1
        if nxt == BARI_YE:
            self.independent("e")
            return j + 1
        self.independent("i" if ZER in found else "u" if PESH in found else "a")
        return j

    def consonant(self, i: int) -> int:
        """The consonant at `i` and the vowel after it; returns the next index."""
        c = self.chars[i]
        found, j = self.marks(i + 1)
        if c == NOON and self.out and self.out[-1].vowel is not None and not (found - {SUKUN}):
            nxt = self.at(j)
            if nxt in URDU_CONSONANTS and nxt not in HE | YE | {WAW, DO_CHASHMI, NOON}:
                self.out[-1].coda.append(ANUSVARA)  # a nasal before a consonant: अंदर, संभाल
                return j
        letter, nukta = URDU_CONSONANTS[c]
        cluster: list[tuple[str, bool]] = [(letter, nukta)]
        if self.at(j) == DO_CHASHMI:
            if not nukta and letter in ASPIRATE:
                cluster = [(ASPIRATE[letter], False)]
            elif letter == "ड" and nukta:
                cluster = [("ढ", True)]
            else:
                cluster.append(("ह", False))
            more, j = self.marks(j + 1)
            found |= more
        if SHADDA in found:
            cluster = [(letter, nukta), *cluster]
        vowel, inherent, j = self.vowel_after(found, j)
        self.out.append(_Akshara(consonants=cluster, vowel=vowel, inherent=inherent))
        return j

    def vowel_after(self, found: set[str], j: int) -> tuple[str | None, bool, int]:
        """A consonant's vowel from its marks and the letter at `j`.

        Returns (vowel, inherent, next index)."""
        nxt = self.at(j)
        if SUKUN in found:
            return None, False, j
        if SUPERSCRIPT_ALIF in found:
            return "aa", False, j
        if ZABAR in found:
            if nxt in YE and not self.glides(j):
                return "ai", False, j + 1
            if nxt == WAW and not self.glides(j):
                return "au", False, j + 1
            if nxt in ALIFS or nxt == ALIF_MADDA:
                return "aa", False, j + 1
            return "a", False, j
        if ZER in found:
            if nxt in YE and not self.glides(j):
                return "ii", False, j + 1
            return "i", False, j
        if PESH in found:
            if nxt == WAW and not self.glides(j):
                return "uu", False, j + 1
            return "u", False, j
        if nxt in ALIFS or nxt in (AIN, ALIF_MADDA):
            return "aa", False, j + 1
        if nxt == WAW and not self.glides(j):
            return "o", False, j + 1
        if nxt in YE:
            if self.glides(j):
                return "i", False, j  # the ye glides into the next vowel: लिए → liye
            return "ii", False, j + 1
        if nxt == BARI_YE:
            return "e", False, j + 1
        if nxt in HE and j == self.letters[-1] and len(self.letters) >= 3:
            return "aa", False, j + 1  # a final he after a consonant is the vowel a: पैसा, ज़्यादा
        return "a", True, j


def _urdu_run(chars: list[str]) -> str:
    syllables = _UrduReader(chars).read()
    if not syllables:
        return ""
    _apply_schwa_rules(syllables)
    return "".join(
        _cluster_roman(s.consonants) + _vowel_roman(syllables, k) + _coda_roman(syllables, k)
        for k, s in enumerate(syllables)
    )


def _urdu_word(word: str) -> str:
    chars = [c for c in unicodedata.normalize("NFKC", word) if c not in URDU_IGNORED]
    key = "".join(chars)
    if key in URDU_EXCEPTIONS:
        return _word(URDU_EXCEPTIONS[key])
    # A letter with no rule is kept as it is (never dropped silently) and splits the word around it.
    out: list[str] = []
    run: list[str] = []
    for c in chars:
        if c in URDU_KNOWN:
            run.append(c)
            continue
        out.append(_urdu_run(run))
        out.append(c)
        run = []
    out.append(_urdu_run(run))
    return "".join(out)


def _urdu_other(c: str) -> str:
    return URDU_DIGITS.get(c) or URDU_PUNCTUATION.get(c) or ""


def canonical(text: str) -> str:
    """Roman Hinglish for `text`: Devanagari and Urdu runs transliterated, everything else left as
    it is."""
    text = _DEVA_WORD.sub(lambda m: _word(m.group(0)), text)
    text = _DEVA_OTHER.sub(lambda m: DIGITS.get(m.group(0)) or PUNCTUATION[m.group(0)], text)
    text = _ARABIC_WORD.sub(lambda m: _urdu_word(m.group(0)), text)
    return _ARABIC_OTHER.sub(lambda m: _urdu_other(m.group(0)), text)


# ─── script_of ────────────────────────────────────────────────────────────────────────────────────


def _is_latin(c: str) -> bool:
    o = ord(c)
    return (
        ("a" <= c <= "z")
        or ("A" <= c <= "Z")
        or (0x00C0 <= o <= 0x024F and o not in (0xD7, 0xF7))
        or 0x1E00 <= o <= 0x1EFF
        or 0x2C60 <= o <= 0x2C7F
        or 0xA720 <= o <= 0xA7FF
        or 0xFF21 <= o <= 0xFF3A
        or 0xFF41 <= o <= 0xFF5A
    )


def _is_devanagari(c: str) -> bool:
    o = ord(c)
    in_block = 0x0900 <= o <= 0x097F or 0xA8E0 <= o <= 0xA8FF or 0x1CD0 <= o <= 0x1CFF
    return in_block and not (0x0964 <= o <= 0x0970)  # dandas, digits, abbreviation sign


def script_of(text: str) -> ScriptTag:
    """`latn`, `deva`, `mixed` (letters of more than one script) or `other` (no Latin or
    Devanagari letters, or no letters at all)."""
    seen: set[str] = set()
    for c in text:
        if _is_devanagari(c):
            seen.add("deva")
        elif _is_latin(c):
            seen.add("latn")
        elif c.isalpha():
            seen.add("other")
        if len(seen) > 1:
            return "mixed"
    if len(seen) == 1:
        tag = seen.pop()
        if tag in ("latn", "deva"):
            return tag  # type: ignore[return-value]
    return "other"


# ─── fold ─────────────────────────────────────────────────────────────────────────────────────────

_FOLD_STEPS: tuple[tuple[str, str], ...] = (
    ("ph", "f"),
    ("w", "v"),
    ("z", "j"),
    ("q", "k"),
    ("chh", "ch"),
    ("chch", "ch"),
    ("ee", "i"),
    ("ii", "i"),
    ("oo", "u"),
    ("uu", "u"),
)
_REPEAT = re.compile(r"([a-z])\1+")
_FINAL_NASAL = re.compile(r"(?<=[aeiou])n$")
_WORD = re.compile(r"\w+")


def _fold_word(word: str) -> str:
    while True:
        before = word
        for old, new in _FOLD_STEPS:
            word = word.replace(old, new)
        word = _REPEAT.sub(r"\1", word)
        if len(word) >= 3:
            word = _FINAL_NASAL.sub("", word)
        if word == before:
            return word


def fold(text: str) -> str:
    """The search form of `text`: canonical Roman, lowercased, diacritics stripped, spelling
    variants merged, words separated by single spaces. Queries and documents use the same fold."""
    roman = unicodedata.normalize("NFKD", canonical(text))
    roman = "".join(c for c in roman if not unicodedata.combining(c)).casefold()
    return " ".join(_fold_word(w) for w in _WORD.findall(roman) if w.strip("_"))
