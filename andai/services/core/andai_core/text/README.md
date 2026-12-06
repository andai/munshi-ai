# andai/services/core/andai_core/text

The normaliser: the one module that transcript display, search indexing, MoM input and the STT eval
harness use to put Hindi and Hinglish text into one script. `normalise.py` is pure and deterministic:
mapping tables and a few rules, with no network, no model and no randomness. The same input gives the
same output on every run and every machine.

- `canonical(text)` turns each run of Devanagari or Urdu (Arabic script) into Roman Hinglish
  (`कल` and `کل` → `kal`, `क्या` and `کیا` → `kya`, `है` and `ہے` → `hai`). Latin text, other
  scripts, spacing and punctuation are left exactly as they are. Devanagari, Arabic-Indic and Urdu
  digits become `0-9`; `।`, `॥`, `॰` and `۔` become `.`, and `،` `؟` `؛` become `,` `?` `;`.
  The function is idempotent.
- `script_of(text)` returns `latn` or `deva` for letters of one script, `mixed` for letters of more
  than one script, and `other` when there are no Latin or Devanagari letters (or no letters at all).
  These are the only four tags: Urdu-only text is `other`, Urdu with Latin or Devanagari is `mixed`.
  Callers tag the raw text, so the tag still shows the script the STT returned.
- `fold(text)` is the search form. It runs `canonical`, lowercases, strips diacritics, merges
  spelling variants and puts single spaces between words. A query gets the same fold as a document,
  so `kya`, `kyaa` and `क्या` all meet.

## Rules of `canonical`

1. **Letters.** Each consonant, independent vowel and matra has one Roman spelling in the table.
   Aspirates are written `kh gh chh jh th dh ph bh`, `श`/`ष` are `sh`, and `व` is `v`.
   - Nukta letters become the plain letter Hinglish writers use: `ज़` → `z`, `फ़` → `f`, `ड़` → `d`,
     `ढ़` → `dh`, `क़` → `k`, `ख़` → `kh`, `ग़` → `g`. The precomposed and decomposed forms give the
     same result.
   - `ऑ`/`ॉ` are `o`, and `ऍ`/`ॅ` are `e`. Zero-width joiners, avagraha and Vedic accents are
     dropped.
2. **Long vowels.** `आ/ा`, `ई/ी` and `ऊ/ू` are `aa`, `ee` and `oo` inside a word, and `a`, `i` and `u`
   at the end of a word (`काम` → `kaam`, `का` → `ka`).
   - Before a final nasal, `ī` is shortened (`नहीं` → `nahin`), while `ā` and `ū` stay long
     (`हाँ` → `haan`, `हूँ` → `hoon`).
   - A word that is only an independent vowel keeps it long (`आ` → `aa`).
3. **Conjuncts.** A virama joins consonants into one cluster (`क्या` → `kya`). A stop doubled with
   itself or its aspirate keeps one letter for the first half (`पक्का` → `pakka`,
   `अच्छा` → `acchha`, `बुद्धि` → `buddhi`).
4. **Nasals and visarga.**
   - Anusvara is `m` before `प फ ब भ म` and `n` everywhere else (`संपर्क` → `sampark`,
     `हिंदी` → `hindi`).
   - Chandrabindu is always `n`.
   - Visarga is `h`.
5. **Schwa.**
   - Word-final: the inherent `a` of the last letter is dropped (`कल` → `kal`). It is kept in a
     one-letter word (`न` → `na`) and after a final conjunct that ends in `य`, `र` or `व`
     (`मित्र` → `mitra`, `राज्य` → `raajya`).
   - Medial: the inherent `a` of a single consonant is dropped when the letter before it has a vowel
     and the letter after it is a single consonant with a vowel (V C a C V). The scan runs right to
     left, so `समझना` → `samajhna` and `कमल` → `kamal`, never `kml`. Before a conjunct the `a`
     stays, since dropping it would make a cluster of three (`नमस्ते` → `namaste`,
     `कुलकर्णी` → `kulkarni`). Anything else keeps its `a`.
6. **Glide.** An independent `ए`/`ऐ` after `a`, `ā`, `i` or `ī` takes a `y` (`लिए` → `liye`,
   `गए` → `gaye`, `चाहिए` → `chaahiye`), but not after `u` (`हुए` → `hue`).
7. **Exceptions.** These are whole words whose rule output is not the usual Hinglish spelling. Keep
   the list short: `में` → `mein`.

## Rules of `canonical` for Urdu

An Urdu word is read into the same syllables as a Devanagari word, and rules 2–6 above then spell
it, so `ہم`, `हम` and `ham` all come out `ham`.

1. **Consonants.** Each letter becomes its Devanagari consonant: `ک` `k`, `گ` `g`, `ٹ` `t`, `ڈ` `d`,
   `ش` `sh`, `چ` `ch`. Letters for Perso-Arabic sounds take the nukta spelling (`ز` `ذ` `ض` `ظ` `ژ`
   → `z`, `ف` → `f`, `خ` → `kh`, `غ` → `g`, `ق` → `k`, `ڑ` → `d`); `ث` `ص` are `s`, `ط` is `t`,
   `ح` and `ہ` are `h`.
   - `ھ` after a consonant makes its aspirate (`بھ` → `bh`, `چھ` → `chh`, `ڑھ` → `dh`).
   - Shadda doubles the consonant (`پکّا` → `pakka`).
2. **Vowel letters after a consonant.** `ا` (and `ع`, `آ`) is a long `a`, `و` is `o`, `ی` is a long
   `i`, `ے` is `e`, all spelt by rule 2 (`کھانا` → `khaana`, `کی` → `ki`, `کو` → `ko`, `کے` → `ke`).
   A `ی` before another vowel letter is `i` plus a `y` glide (`لیے` → `liye`). A final `ہ` after a
   consonant in a word of three or more letters is the vowel `a` (`زیادہ` → `ziyaada`); in a
   two-letter word it stays `h` (`یہ` → `yah`, as `यह`).
3. **Vowels with no consonant before them.** At the start of a word `ا` is `a`, `او` is `au` and
   `ای` is `e` (`اپنا` → `apna`, `اور` → `aur`, `ایک` → `ek`); `آ` is `aa`. `ئ` stands for the vowel
   of the letter after it (`کوئی` → `koi`, `گئے` → `gaye`), `ؤ` is `o` (`جاؤ` → `jaao`). A `و` or
   `ی` at the start of a word, or between vowels, is `v` or `y`.
4. **The unwritten vowel.** Urdu usually leaves short vowels unwritten. A consonant with no vowel
   letter or mark after it takes the inherent `a`, and the Devanagari schwa rules drop it where
   Hindi does (`کرنا` → `karna`, `سمجھنا` → `samajhna`). Zabar, zer and pesh, when written, give
   `a`, `i` and `u` (`مِلیں` → `milin`); sukun gives no vowel.
5. **Nasals.** `ں` is `n` (`ہاں` → `haan`, `نہیں` → `nahin`). `ن` before a consonant is a nasal on
   the syllable before it, `m` before a labial (`اندر` → `andar`, `سنبھال` → `sambhaal`).
6. **Frequent words.** A short table spells words whose short vowels the rules cannot guess by their
   Devanagari form: `ہے` `ہیں` `میں` `کیا` `کیوں` `کہ` `نہ` `تم` `ہوں` `مجھے` `تمہیں` `کچھ` `بہت`
   `لیکن` `پھر` (`میں` is read as `में`, `mein`).
7. **Other signs.** Presentation forms read as their base letters; tatweel, joiners, hamza marks and
   Quranic signs are dropped. A letter with no rule is kept as it is, never dropped, so the STT eval
   harness can count it.

## Rules of `fold`

`fold` applies the steps below to each word and repeats them until nothing changes:

- `ph`→`f`, `w`→`v`, `z`→`j`, `q`→`k`, `chh`/`chch`→`ch`, `ee`/`ii`→`i`, `oo`/`uu`→`u`;
- runs of the same letter become one letter (`kyaa` → `kya`, `pakka` → `paka`);
- a final `n` after a vowel is dropped in a word of three letters or more. This is how a written
  nasal meets an unwritten one (`nahin`/`nahi`, `haan`/`ha`).

These steps merge some English words too (`plan` → `pla`). Queries and documents are folded the
same way, so this costs only a little precision.

## Limits

- Not tuned or measured against a full ASR eval set.
- Urdu short vowels are guessed: an unwritten one is always `a` before the schwa rules
  (`ملیں` → `malin`, not `milen`), and `و`/`ی` are always `o`/long `i` after a consonant, never `u`
  or `e`. `fold` merges the long and short spellings, not `a` with `i` or `u`. Urdu words the
  frequent-word table does not hold may therefore miss their Devanagari form in search.
- The schwa rules are the two above and nothing more. Words that need epenthesis or a different
  deletion come out literal (`ख़त्म` → `khatm`, not `khatam`). English loanwords written in
  Devanagari come out as they are spelt (`ऑफ़िस` → `ofis`).
- Long vowels inside a word are always doubled (`राम` → `raam`), where many writers use one letter.
  `fold` merges both spellings.
