# stream2sentence 1.2.1

- Turkish company names stay in one sentence: `Ltd. Şti.`, `San. ve Tic. A.Ş.` and `San. Tic. Ltd. Şti.`, in mixed and upper case; `San.` and `Tic.` are new Turkish abbreviations, and `Ltd.` before any other capitalised word still ends its sentence (#31)
- upper-case abbreviations with a dotted capital `İ` are recognised (`NİS.`, `EKİ.`, `BİNB.`, `ŞTİ.`), so `15 NİS. 2025` stays whole like `15 Nis. 2025` (#31)

# stream2sentence 1.2.0

- fragment and sentence delimiters now work in every supported script: each listed mark also stands for its forms in other scripts (`,` adds `，` `、` `،`; `.` adds `。` `．` `｡`; `!` `?` `:` `;` add their fullwidth and Arabic forms; `…` adds `⋯` `‥`; `-` or any dash adds `—` `–` `―`), so callers that pass western marks also cut Chinese, Japanese and Arabic-script text
- new exports `FRAGMENT_DELIMITERS` and `SENTENCE_DELIMITERS`, now the defaults of `sentence_fragment_delimiters` and `full_sentence_delimiters`, and `expand_delimiters(s)`, which shows what a delimiter string stands for
- dashes: a spaced en dash is a break, while ranges (`10–20`), minus signs and compounds are not; doubled CJK dashes are one break
- an ellipsis (`...`, `…`, `……`) is a break whatever follows; `…?` stays together
- a word ending in an accented letter (`problème.`, `schön.`) is no longer taken for an abbreviation
- an ordinal with a period (`am 3. Mai`) stays in its sentence in languages that write ordinals so
- closing quotes after a sentence end in German and French style stay with their sentence; a comma inside quotes keeps its closing quote; a comma after a time is a break; a fragment of punctuation only is never released
- a dotted initialism used as an adjective no longer ends its sentence: an office holder after it (`a U.S. Senator`, `the U.N. Envoy`, `E.U. Commissioner`) and any initialism after a word that needs a noun (`a`, `an`, `another`, `any`, `each`, `every`, `former`, `no`) stay in the sentence; `He lives in the U.S. It is large.` still splits

# stream2sentence 1.1.3

- `minimum_later_fragment_length`: after a stream's first output, a quick fragment inside a sentence needs that many characters, so later sentences are spoken whole instead of being cut at their first comma. Off by default.
- relicensed under the Apache License 2.0; releases up to and including 1.1.2 stay under the MIT License (#30)

# stream2sentence 1.1.2

- keeps the rupee and rupiah abbreviations `Rs.`, `Re.` and `Rp.` with the amount after them (#29)
- time-based splitting no longer repeats part of a sentence when joined sentences were separated by repeated whitespace (#27, #28)
- README explains the LLM-to-TTS use case and how to read the demo video, and adds a quick start

# stream2sentence 1.1.1

- releases a complete sentence at the end of an `AvailableTextRun` without waiting for further text
- rearms quick yield for the next sentence after a fast fragment completes a sentence
- applies leading character filtering to every output
- `cleanup_text_links` keeps surrounding punctuation and text, and removes URL fragments (#20, #23)
- time-based splitting finds earlier split points and recognises more abbreviations, including after brackets, quotes and newlines (#22, #24, #26)

# stream2sentence 1.1.0

- adds opt-in `AvailableTextRun` to keep queued later sentences together while preserving early output for the first fragment
- improves multilingual sentence boundaries, Urdu punctuation, and Chinese/Japanese spacing (#16, #17, #18)
- fixes Stanza language selection when using multiple languages
- fixes duplicate output after `flush()` and preserves queued text when tokenization fails
- supports custom tokenizers returning iterators
- adds complete release checks and includes the MIT license in both package formats
