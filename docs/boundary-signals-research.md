# Boundary signals per language: research and status

Goal in one sentence: a TTS fragment should end exactly where a speaker would make a prosodic break, and stream2sentence should recognise that place as early as the characters allow, in each of the ten languages Miep speaks (en, zh, ja, de, es, fr, it, pt, ru, ko).

Terms used below:

- A *fragment end* (or *cut*) is a place where the splitter releases text to the TTS. A take that ends at a real break (comma, colon, dash, sentence end) gets a natural clause melody; a take that ends elsewhere needs an acoustic merge.
- A *delimiter* is a character the caller lists in `sentence_fragment_delimiters`. Only listed characters are ever considered; the boundary detector (`QuickYieldBoundaryDetector.classify` in `stream2sentence/quick_yield_boundary.py`) then answers SPLIT, REJECT or HOLD (wait for more characters).
- *Lookahead* is how many characters after the mark must arrive before the decision is known. At typical LLM speed one character costs the listener about 30 ms.
- *Strength*: **strong** = sentence end, long pause and final melody; **clause** = clear break with continuation melody (comma after an introductory word, colon, semicolon, dash, ellipsis); **weak** = short or optional break (enumeration comma in a short list, the Chinese enumeration comma `、`).

Method: own knowledge of the orthographies, checked against Unicode properties where it matters (general category Pi/Pf for quotation marks, Pd for dashes, script by character name); and, for the "today" column, by streaming short texts one character at a time through `SentenceSplitter` (every-fragment quick yield, minimum lengths 0) with the RealtimeTTS speech server's delimiter string `.?!;:,\n…)]}。-—`. The measurement set is `tests/test_data/boundary_openings.json` (20 annotated openings per language) and the tool is `tools/eval_boundary_signals.py`. Where I am not sure, the row says so.

"Today" values: **yes** = detected as a cut; **no** = never a cut; **wrong** = cut at the wrong place or a wrong extra cut; **n/a** = the character is not a delimiter, which is correct.

## Marks shared by the Latin and Cyrillic languages (en, de, es, fr, it, pt, ru; also used in ko)

| Signal | Strength | Not a break when | Computable test | Lookahead | Today |
|---|---|---|---|---|---|
| `.` | strong | decimal `3.5`, thousands `1.000` (de, es, it, pt), version `2.0`, domain `example.com`, abbreviation `z.B.`/`Dr.`, initials `U.S.`, ordinal `3.` (de), list number `1.` | next char is a letter or digit (inside a token); number before it plus ordinal convention (de); abbreviation (see "word lists" below) | 2 (space and the next visible char; abbreviations decide later) | yes; **wrong** for German ordinals (`am 3. Mai`); **no** for words that end in an accented letter plus letters matching an ASCII abbreviation (`problème.` matches `me.`, `sûr.` matches `r.`, `schön.` matches `n.`) |
| `!` `?` | strong | inside a URL query `?x=`; brand names (`Yahoo!`) | next char continues a token; next visible char lowercase or `,` | 2 | yes |
| `?!` `!!` `?..` | strong | same | run of terminal marks is absorbed | 2 | yes |
| `,` | clause or weak | decimal comma `3,5` (de, es, fr, it, pt, ru), thousands `1,500` (en) | digit before and digit after | 0, or 1 after a digit | yes; **no** after a time (`10:30, okay`) |
| `;` | clause | emoticon `;)` | next char is `)` `(` or `-` | 0 | yes (emoticon not guarded) |
| `:` | clause | time `10:30`, ratio `3:1`, URL scheme `https:`, emoticon `:)` | token char on both sides | 1 after a letter or digit, 0 after a space (French) | yes (emoticon after a space not guarded) |
| `…` | clause (hesitation) or strong | `…?` `…!` (the ellipsis is part of a terminal run); `(…)` omission | next char is a terminal mark or closer | 1 | **wrong**: cut before `?`/`!`, leaving `?` as its own fragment |
| `...` | same as `…` | dots inside a token | next char continues a token | 1 | **no** when the next word is lowercase (`Let me think... yes,`); yes when it is capitalised |
| `—` em dash | clause | year or number range `1990—2000` (rare) | digit on both sides | 0 (1 after a digit) | yes; **wrong** for `, —` (Russian attribution) and `——` (a dash-only fragment is released) |
| `–` en dash | clause when spaced (` – `, very common in German LLM text); a range or link when unspaced (`10–20`, `3–1`, `Berlin–Paris`); minus `–3` | unspaced between letters or digits; a digit right after it | 1 | **no** (not in the server string or the library default) |
| ` - ` spaced hyphen, `--` | clause (typewriter dash) | compound `E-Mail`, `dit-il`, minus `-3` | next char continues a token | 1 | yes |
| `―` horizontal bar | clause (used in ja as `――`, sometimes in ru) | – | as em dash | 0 | **no** |
| `\n` | strong | – | – | 0 | yes |
| `)` `]` `}` | clause (end of a parenthetical) | closes a value `(3)`, `f(x)` | opener in the same token | 0 to 1 | yes (only when passed; the server passes them only for some engines) |
| closing quote after a terminal mark `."` `!”` `.»` `!“` (de) `!«` (de) | part of the terminal | – | a quote mark (Unicode Pi/Pf, ASCII `"` `'`) directly after the terminal; it opens the next sentence only if a letter follows it with no space | as the terminal | yes for `” ’ » "`; **wrong** for German `“` and `«` as closers and for French `» ` after a no-break space |
| URL, e-mail `a@b.com` | – | – | `://`, token chars around the mark | – | yes |
| emoticon `:)` `;-)` | none | – | mark followed by `)` `(` `-` without space | – | **wrong** (`:` cut, `)` left as a fragment) |

## en (English)

| Signal | Strength | Not a break / test | Today |
|---|---|---|---|
| shared marks above | | | as above |
| `Mr.` `Dr.` `e.g.` `U.S.` `3 p.m.` | none | abbreviation, initials, time: English abbreviation and continuation word lists (see "word lists") | yes (rejects correctly) |
| `1,500` thousands | none | digit on both sides | yes |
| Unspaced em dash `fine—really` | clause | – | yes |
| ` – ` spaced en dash | clause | British style; unspaced `10–20` is a range | **no** |
| `,"` (comma inside quotes, US style) | clause | the closer after the comma belongs to the fragment | **wrong** (the comma is cut at once and the `"` starts the next fragment) |

## de (German)

| Signal | Strength | Not a break / test | Today |
|---|---|---|---|
| ` – ` spaced en dash | clause, very frequent in German LLM replies | unspaced `10–20`, minus `–3` | **no** |
| `3,5` decimal, `1.500.000` thousands | none | digits on both sides | yes |
| ordinal `am 3. Mai`, `24. Dezember` | none | 1-3 digit number + `.` + space; German writes ordinals with a period, so a bare number before a period is far more often an ordinal than a sentence end; a following lowercase word or a following capitalised word cannot tell them apart (German nouns are capitalised) | **wrong** (cut after `3.`) |
| `z.B.`, `d.h.`, `usw.` | none | German abbreviation list (data file) | yes |
| quotes `„…“` and `»…«` | the closer belongs to the sentence | `“` (U+201C) and `‘` close in German; `«` closes in the `»…«` style. Test: a quote char right after a terminal mark with a space or end after it is a closer | **wrong** (`“` and `«` start the next fragment) |
| `schön.` and other words ending in a non-ASCII letter + ASCII letters | strong | abbreviation match must not start inside a Latin word | **no** (`schön.` matches the abbreviation `n.`) |

## fr (French)

| Signal | Strength | Not a break / test | Today |
|---|---|---|---|
| space before `: ; ! ?` (U+00A0 no-break space or U+202F narrow no-break space) | as the mark | the space is whitespace for `str.isspace()`; nothing to do | yes |
| `« … »` with inner no-break spaces | closer belongs to the sentence | `»` after whitespace after a terminal mark is still a closer: closers that follow the terminal after only whitespace and are themselves followed by whitespace or end belong to it | **wrong** (`Je viens demain.` is cut, `»` starts the next fragment) |
| `3,50 euros`, `1 500` (narrow no-break space as thousands separator) | none | digits on both sides; the space is not a delimiter | yes |
| `M. Dupont` | none | abbreviation list | yes |
| `problème.` `même.` `système.` `thème.` `sûr.` | strong | abbreviation must not match the tail of a Latin word | **no** (matched as `me.` and `r.`) |
| `dit-il`, `n’est-ce pas` | none | hyphen between letters | yes |
| `10h30` | none | no delimiter | n/a |

## es (Spanish)

| Signal | Strength | Not a break / test | Today |
|---|---|---|---|
| `¡` `¿` | open a sentence, never end one | not delimiters; a cut before them comes from the preceding mark | n/a (correct) |
| `3,50`, `1.500` | none | digits on both sides | yes |
| `Sr.` `Sra.` `Dr.` | none | abbreviation list | yes |
| ` — ` dialogue / parenthetical dash | clause | as em dash | yes |
| `...` + lowercase | clause | as shared | **no** |

## it (Italian), pt (Portuguese)

Same as Spanish without the inverted marks. Italian `sig.` `dott.` and Portuguese `Sr.` `Sra.` `R$` come from the data lists; `R$ 3,50` is handled by the digit test. Italian `l'ha`, `c'è` use an apostrophe, never a delimiter. Today: everything yes except `...` + lowercase (**no**) and the en dash (**no**).

| Signal | Strength | Not a break / test | Today |
|---|---|---|---|
| `,` `.` `:` `;` `!` `?` | as shared | as shared | yes |
| `...` + lowercase | clause | – | **no** |
| ` – ` | clause | as shared | **no** |
| ` — ` | clause | – | yes |

## ru (Russian)

| Signal | Strength | Not a break / test | Today |
|---|---|---|---|
| ` — ` dash replacing the copula (`Москва — столица`), and in direct speech | clause | – | yes |
| `, —` and `. —` after direct speech (`«Да», — сказал он`) | one clause break; the dash belongs to the following attribution | a fragment that would consist of marks only must not be released | **wrong** (`—` released alone, twice per sentence) |
| `«…»` and `„…“` quotes | closer belongs to the sentence | Pi/Pf rule as in German | yes for `»`; `“` as in German |
| `3,50` decimal, `1 500` (no-break space) thousands | none | digits on both sides | yes |
| `т. е.`, `т.д.`, `г.` | none | Russian abbreviation list (data file) | yes |
| `...` + lowercase | clause | – | **no** |

## ko (Korean)

Korean uses western marks with spaces between words (eojeol). `,` `.` `?` `!` `:` `…` work as in English; `、` and fullwidth marks are not used. Unsure: Korean colon usage in speech-like replies is rare; I annotated it as a clause break. Today: yes for all marks in the set; `...` + Hangul is cut because Hangul has no case and `islower()` is false, which happens to be right.

| Signal | Strength | Not a break / test | Today |
|---|---|---|---|
| `.` `!` `?` `,` `…` | as shared | `3.5`, `10:30`, `2.0` | yes |
| `"…"` quotes inside a sentence (`"내일 올게요"라고`) | none | – | n/a (correct) |

## zh (Chinese)

| Signal | Strength | Not a break / test | Lookahead | Today |
|---|---|---|---|---|
| `。` | strong | `3。5` is not used; ASCII token around it | 1 | yes |
| `！` `？` | strong | – | 1 (to absorb `”` `」` and `！？` runs) | **no** with the server string (not listed); yes with the library default |
| `，` (U+FF0C) | clause | `1，000` with fullwidth digits (rare): digit on both sides | 0 (1 after a digit) | **no** (not listed anywhere) |
| `、` (U+3001) enumeration comma | weak (between list items) | – | 0 | **no** |
| `；` `：` | clause | `10：30` with a fullwidth colon: digit on both sides | 0 (1 after a digit) | **no** |
| `……` (two U+2026) and `⋯⋯` (U+22EF) | clause | the pair is one mark | 1 (to absorb the second half) | **wrong** (cut between the halves, the second `…` released alone) |
| `——` (two U+2014) | clause | the pair is one mark | 1 | **wrong** (cut between the halves) |
| `“…”` `「…」` `《…》` | closer belongs to the sentence; `“` after `。` opens the next one | Pi after a terminal followed by a letter opens; followed by space/end/punctuation closes | as terminal | yes |
| ASCII `3.5`, `2.0`, `10:30`, `test@example.com` | none | ASCII token chars on both sides | 1 | yes |
| `．` fullwidth full stop, `｡` halfwidth | strong (rare in LLM output) | fullwidth digits on both sides | 1 | **no** |

## ja (Japanese)

| Signal | Strength | Not a break / test | Lookahead | Today |
|---|---|---|---|---|
| `。` | strong | – | 1 | yes |
| `！` `？` | strong | – | 1 | **no** with the server string |
| `、` (読点) | clause: the general Japanese comma, the main mid-sentence pause | also between list items (weak) | 0 | **no** |
| `，` `．` (used instead of `、。` in technical writing) | clause / strong | digits on both sides | 0 / 1 | **no** |
| `：` `；` | clause (rare) | digits on both sides | 0 | **no** |
| `……` `‥` | clause | the pair is one mark | 1 | **wrong** (split between halves) |
| `――` (two U+2015 horizontal bar) and `——` | clause | the pair is one mark | 1 | **no** (U+2015 not a delimiter) |
| `〜` wave dash (U+301C), `～` | range (`10時〜12時`) or a lengthened vowel (`そうですね〜`); neither is a clear break | – | – | n/a (correctly not a delimiter) |
| `「…」` `『…』` | closer belongs to the sentence; no break inside `「明日来ます」と` | – | – | yes |

## Which delimiter characters a caller must pass

A mark the caller does not list is never a fragment end, whatever the detector would say. The RealtimeTTS speech server passes `.?!;:,\n…)]}。-—` (or without `)]}`), which misses `！ ？ ， 、 ； ： ．`, the en dash `–`, the horizontal bar `―` and `⋯`. The library's own default `.?!;:,\n…)]}。！？؟।۔-` misses the fullwidth clause marks, both `—` and `–`. A Chinese or Japanese reply therefore gets no clause cut at all and, with the server string, no quick sentence cut at `！？` either (they come later through the sentence tokenizer, after its context delay of about 12 characters).

Recommendation: the library should not rely on callers knowing every script's marks. Two complementary measures, both implemented in phase 2:

1. Each listed delimiter stands for its whole class: listing `,` also enables `，` `、` `،` (and `﹐`); `.` enables `．` `｡` `。`; `!` `?` `:` `;` enable their fullwidth forms; `…` enables `⋯` `‥`; `-` or `—` enables `–` `—` `―`. A caller who passes the western marks gets every script's equivalent; the detector decides context per character. This is a table of characters per writing system, not a vocabulary.
2. One all-language default, exported as `stream2sentence.FRAGMENT_DELIMITERS`, used as the new `SentenceSplitter` default. Per-language defaults are not needed and would be worse: replies mix scripts (a Chinese reply with an English product name), and a mark that does not occur in a language costs nothing.

## Lookahead per mark (characters after the mark before the decision is known)

| Mark | Today | After phase 2 | Why |
|---|---|---|---|
| `,` `，` `、` `;` `；` `\n` | 0 (1 after a digit) | 0 (1 after a digit, or while a quote opened in this fragment is still open) | digits: `3,5`; open quote: a closer may follow (`"Well," he said`) |
| `:` `：` | 1 after a letter/digit, else 0 | same | `10:30`, `https:` |
| `—` | 0 | 0 after Latin/Cyrillic text, 1 after a digit or after CJK text | `1990—2000`; CJK writes `——` as one mark |
| `–` | not a delimiter | 1 | range `10–20`, minus `–3`, compound `Berlin–Paris` |
| `-` | 1 | 1 | compound, minus |
| `…` `...` | 0 / ≥2 | 1 | `…?`, `……`, `....` |
| `.` | ≥2 | ≥2 | abbreviation and number tests need the next word's start |
| `!` `?` | 2 | 2 | lowercase continuation test; could be 1 (see "left") |
| `。` `！` `？` | 1 | 1 | absorb `」` `”` and runs |

## Weaknesses, ordered by how much they matter for a spoken reply

Baseline on the 200 openings (server delimiter string, every-fragment mode): 217 cuts found, 48 missed, 10 wrong. Library default string: 209 found, 56 missed, 7 wrong. Details in the before/after table at the end.

1. **Chinese and Japanese clause marks are not delimiters** (`，` `、` `；` `：`, and `！` `？` in the server string). zh lost 20 of 28 cuts, ja 14 of 23. A Chinese reply is spoken in whole sentences only, its first fragment waits for the first `。`.
2. **Accented Latin words are mistaken for abbreviations** (`problème.` `même.` `système.` `sûr.` `schön.`): the matching rule accepts an ASCII abbreviation after any non-ASCII character, meant for CJK text but also hitting `è` `û` `ö`. French loses ordinary sentence ends; this is also a bug in the sentence tokenizer, not only in quick yield.
3. **The en dash is not handled** (not a delimiter anywhere, no rule for ranges or minus). German and English LLM replies use ` – ` constantly as a clause dash.
4. **`...` before a lowercase word is not a cut** although it is a hesitation pause (`Let me think... yes,`), while `…` is. Same signal, different result, in every Latin and Cyrillic language.
5. **Mark-only fragments**: `, —` (Russian direct speech), `——` and `……` (Chinese, Japanese), `…?` release a fragment that contains only punctuation, which the TTS speaks as silence or noise and which costs a take.
6. **German ordinals** `am 3. Mai`, `24. Dezember` are cut inside a date.
7. **Closing quotes after a terminal mark are lost in German and French style**: `„…“`, `»…«`, `« … »` with no-break spaces. The closer becomes the start of the next fragment.
8. **Comma inside quotes** (`"Well," he said`): the closing quote starts the next fragment. Rare in assistant replies.
9. **Emoticons** `:)` `;)`: rare in Miep replies; cut at the mark.
10. **Lookahead of 2 for `!` `?`**: a possible 30 ms saving per exclamation or question, at the risk of cutting `Yahoo! is`.
11. **A comma after a time is never a cut** (`Meet me at 10:30, okay?`, `La reunión es a las 10:30, el 3 de mayo`): the comma rule rejected any comma whose token contains `:`. Found by the held-out set, not by my own; an existing test pinned this behaviour.

## Phase 2: what changed

All decisions below use characters, their Unicode category or width, the script of a neighbouring character, and the structure of the text around the mark. No word list was added or extended.

| Weakness | Change | Where | Lookahead |
|---|---|---|---|
| 1. CJK marks not delimiters | `expand_delimiters()`: each listed mark enables its other scripts' forms (`,` → `，、،﹐﹑`, `;` → `；؛﹔`, `:` → `：﹕`, `.` → `。．｡`, `!` → `！﹗`, `?` → `？﹖؟`, `…` → `⋯‥`, `-` or any dash → `—–―`). `SentenceSplitter` applies it to both delimiter arguments. New constants `FRAGMENT_DELIMITERS` (now the default) and `SENTENCE_DELIMITERS`. Detector rules for `，：` between digits, `．｡` like `。` | `quick_yield_boundary.py`, `stream2sentence.py`, `__init__.py` | `，、；` 0; `：` and `，` 1 after a digit; `！？．` 1 |
| 2. Accented words taken as abbreviations | an ASCII abbreviation glued to a non-ASCII character counts only if that character is not a letter or mark of a cased alphabet (Latin, Greek, Cyrillic, Armenian, Georgian, by Unicode name) | `_matching_abbreviation` | unchanged |
| 3. En dash | `_classify_dash`: en dash is a cut when spaced, not before a digit (range, minus) or between two non-space characters (compound); em dash and bar cut at once after Latin/Cyrillic text, wait one char after a digit, a CJK character or another dash; a dash followed by a dash waits for the last one | `_classify_dash` | `–` 1; `—` `―` 0, 1 after digit/CJK/dash |
| 4. `...` + lowercase, `…?`, `……` | runs of 3+ periods and `… ⋯ ‥` are an ellipsis: a cut once the char after the run (with `?!` and closers) is known, unless between digits (`1...5`) or glued inside an ASCII token; `…` is now a quick-yield terminator, so `…?` stays together | `_classify_ellipsis`, `terminal_run_end` | 1 (was 0 for `…`, ≥2 for `...`) |
| 5. Punctuation-only fragments | a quick fragment without any letter or digit is never released; the mark joins the next fragment (`— сказал он,`) | `SentenceSplitter._has_speakable_text` | none |
| 6. German ordinals | languages that write ordinals with a period (`ordinal_period: true` in `language_contexts.json` for de, da, no, fi, cs, sk, sl, hr, sr, hu, pl, tr: a property of the orthography, like a script table) do not cut after a 1-3 digit number + period + space + letter; 4-digit numbers (years) still end sentences | `_classify_ordinal_number` | as `.` (≥2) |
| 7. Closing quotes | `terminal_run_end()`: after a terminal run, closing brackets and quotes are absorbed; a Pi/Pf quote (`“ ‘ « ‹ » ”`) belongs to the run unless a letter or digit follows it without a space (then it opens the next sentence, `。“你好`); a final quote after one no-break space (`demain. »`) is absorbed when a space, punctuation or the end follows. Used by the detector, the streaming cut position and the rule-based sentence tokenizer | `quick_yield_boundary.py`, `stream2sentence.py` | +1 when a quote follows the terminal |
| 8. Comma inside quotes | a comma in a fragment that contains a quote mark waits one char so `"Well,"` keeps its closer | `_classify_comma` | 1 only in fragments with a quote |
| 11. Comma after a time | the comma after a digit is decided by the next char alone (digit → decimal, otherwise a cut) | `_classify_comma` | 1 (as for every comma after a digit) |

Changed expectations in existing tests: `test_quick_yield_does_not_split_time` now expects `Meet me at 10:30,` / `okay?` (the colon is still not cut; new counter-cases `10:30 okay` and `1:12,5` stay whole). `test_urdu_dictionary_words_can_still_end_sentences` with quick yield now expects a first fragment ending at the Arabic comma `،`, because `،` is in the new default delimiters; the test's purpose (dictionary words ending sentences) is unchanged.

Not changed, with reasons:

- **Emoticons** (`:)` `;)`): guarding them would add one character of lookahead to every semicolon and every French spaced colon for a case that is rare in spoken replies; with weakness 5 fixed, a stray `)` no longer becomes its own fragment.
- **`!` `?` at lookahead 2**: shortening to 1 would cut `Yahoo! is` and `"Who?" she asked`; the gain is 30 ms per exclamation or question. Worth measuring on real replies before changing.
- **Colon before direct speech** (`dijo: «Nos vemos mañana».`): cut today; the held-out annotator did not mark it, my set and the German and Chinese tests do. A speaker usually pauses there; I left it as a cut. These are the four "wrong" cuts in the held-out table.
- **The wave dash `〜`** is not a delimiter: it is a range (`10時〜12時`) or a lengthened vowel, neither a clear break.
- **The English word lists** (see above): not extended, not replaced.

## Before and after

Mode: every-fragment quick yield, minimum lengths 0, text streamed one character at a time; "lookahead" is the mean number of characters that had arrived after a found cut when it was released (about 30 ms each). Run with `python tools/eval_boundary_signals.py [--delimiters default] [--data tests/test_data/boundary_openings_heldout.json] [--package-root <copy of the old package>]`.

Own set (`tests/test_data/boundary_openings.json`, 200 openings, written after phase 1, so it knows the weaknesses), with the RealtimeTTS server string `.?!;:,\n…)]}。-—` unchanged:

| lang | before found / missed / wrong | after found / missed / wrong | lookahead before → after |
|---|---|---|---|
| en | 30 / 2 / 0 | 32 / 0 / 0 | 1.07 → 1.09 |
| zh | 8 / 20 / 3 | 28 / 0 / 0 | 0.62 → 0.50 |
| ja | 9 / 14 / 1 | 23 / 0 / 0 | 0.88 → 0.52 |
| de | 25 / 4 / 3 | 29 / 0 / 0 | 1.00 → 1.07 |
| es | 27 / 1 / 0 | 28 / 0 / 0 | 0.81 → 0.86 |
| fr | 20 / 4 / 1 | 24 / 0 / 0 | 0.50 → 0.83 |
| it | 24 / 1 / 0 | 25 / 0 / 0 | 0.83 → 0.88 |
| pt | 26 / 1 / 0 | 27 / 0 / 0 | 0.81 → 0.85 |
| ru | 27 / 1 / 2 | 28 / 0 / 0 | 0.67 → 0.75 |
| ko | 21 / 0 / 0 | 21 / 0 / 0 | 0.90 → 0.90 |
| all | 217 / 48 / 10 | 265 / 0 / 0 | |

With the library's own default delimiters: before 209 / 56 / 7, after 265 / 0 / 0.

Held-out set (`tests/test_data/boundary_openings_heldout.json`, 120 openings written by a separate agent that saw neither the code nor this analysis), server string: before 177 / 34 / 10, after 211 / 0 / 4. Per language after: en 26/0/0, zh 21/0/0, ja 19/0/0, de 23/0/0, es 20/0/1, fr 22/0/0, it 20/0/1, pt 20/0/1, ru 20/0/1, ko 20/0/0; the four wrong cuts are the colon before direct speech discussed above. Real Miep replies from `tts-wire-20261202.jsonl` (25 English replies): identical cuts before and after.

The mean lookahead rises slightly in the Latin languages (fr 0.50 → 0.83) because `…` now waits one character to keep `…?` and `……` together, a comma in a fragment with a quote waits one character, and cuts that used to be missed are now found (those are pure gain). zh and ja fall because their commas are now cut at once.

## What a caller has to change

- A caller that passes its own `sentence_fragment_delimiters` (the RealtimeTTS speech server does) gets the CJK, Arabic-script and dash forms automatically, because each listed mark stands for its class. Nothing has to change for the improvements above.
- To be explicit, or to stop maintaining a hand-written string, use the library's constant: `from stream2sentence import FRAGMENT_DELIMITERS`, and for engines that should not cut at brackets, `FRAGMENT_DELIMITERS.translate(str.maketrans("", "", ")]}"))`. `expand_delimiters(s)` shows what a given string means.
- `RealtimeTTS/opening_units.py` keeps its own `PAUSE_MARKS = ",;:—–、，；："`: once this library version is installed it can ask stream2sentence instead (for example `expand_delimiters(",;:—")`, or call `get_boundary_detector(language).classify(text, index, next_char)` on the last mark), which also covers `：` between digits and `–` in ranges.
- A first fragment of one word (`Well,` `好的，` `はい、`) is only released when `minimum_first_fragment_length` (the server's `first_fragment_min_chars - 1`) is below its length; that is caller configuration, not detection.

## Word lists found in the code (rule: do not decide behaviour from hand-written word lists)

`stream2sentence/quick_yield_boundary.py` decides English periods from about 40 hand-written English word and phrase sets: `_EN_AMBIGUOUS_ABBREVIATIONS`, `_EN_SINGLE_TOKEN_ABBREVIATIONS`, `_EN_EXTRA_ABBREVIATIONS`, `_EN_INITIALISM_CONTINUATION_WORDS`, `_EN_INITIALISM_CONTINUATION_FIRST_WORDS`, `_EN_INITIALISM_CONTINUATION_PHRASES`, `_EN_TIME_ABBREVIATION_CONTINUATIONS`, `_EN_TIME_ZONE_CONTINUATIONS`, `_EN_NAMED_TIME_ZONE_CONTINUATIONS`, `_EN_TIME_CITY_PHRASES`, `_EN_TIME_PHRASE_BLOCKED_STARTERS`, `_EN_MONTH_ABBREVIATIONS`, `_EN_WEEKDAY_ABBREVIATIONS`, `_EN_LABEL_ABBREVIATIONS`, `_EN_LABEL_CHAIN_CONTINUATIONS`, the legal reporter and citation sets, `_EN_STATE_LEGAL_*`, `_EN_TITLE_CHAIN_*`, `_EN_TITLE_NAME_ABBREVIATIONS`, `_EN_PLACE_PREFIX_CONTINUATIONS`, `_EN_REPORT_VALUE_ABBREVIATIONS`, `_EN_COMPANY_SUFFIX_*`, `_EN_STRONG_SENTENCE_STARTERS`, `_EN_SCIENTIFIC_*`, `_EN_LOWERCASE_STYLED_*`, `_EN_LEADING_TIME_PREFIXES`, `_EN_SURNAME_PARTICLES`, `_EN_PUNCTUATED_NAME_CONTINUATIONS`, plus `{"ok.", "okay."}` in `_keep_english_abbreviation`. `stream2sentence/data/language_contexts.json` holds per-language abbreviation lists (en 275, de 275, pt 203, es 200, fr 128, ru 75, ...) and `stream2sentence/avoid_pause_words.py` exports `AVOID_PAUSE_WORDS`. These are exactly the kind of list the rule forbids: they cover the cases their author thought of in one language. I did not extend or rely on them in the changes below.

A computable replacement for the period decision could use only the shape of the two tokens around the period: (a) the token before the period is short (1-4 letters) and has no vowel letter of its script, or is a single letter, or contains an inner period (`z.B`, `U.S`), (b) the next token starts lowercase (in languages whose script has case), or is a digit, (c) the next token is not followed by the sentence's own end within a few characters. A period after a short consonant-only or dotted token followed by a lowercase word or a number is an abbreviation; a period after a normal-length word followed by a capitalised word is a sentence end; the ambiguous rest (short token + capitalised next word: `Dr. Smith` vs `in May. Then`) is decided conservatively as "no cut" in streaming (it costs at most one later cut, never a wrong cut). Vowel letters per script are a table of letters, which the rule allows. This would cover all Latin and Cyrillic languages at once; its precision against the existing lists would have to be measured on the existing English regression corpus before replacing them, which is out of scope here.
