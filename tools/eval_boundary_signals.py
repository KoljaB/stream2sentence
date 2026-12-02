"""Count fragment ends found, missed and wrongly made on annotated reply openings.

Each text in tests/test_data/boundary_openings.json marks a prosodic cut with
'|' and an optional weak cut with '¦'. The text is streamed one character at a
time through SentenceSplitter in every-fragment quick-yield mode (minimum
fragment lengths 0), so every delimiter decision of the boundary detector is
exercised. For each cut that was found, the number of characters that had
arrived after the cut when the fragment was released is the lookahead cost
(about 30 ms of listener latency per character).

Usage:
    python tools/eval_boundary_signals.py [--delimiters server|default|all|<chars>] [--show-errors]
        [--data tests/test_data/boundary_openings_heldout.json] [--package-root DIR]
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
# --package-root DIR evaluates another copy of the package (for before/after).
if "--package-root" in sys.argv:
    sys.path.insert(0, sys.argv[sys.argv.index("--package-root") + 1])
else:
    sys.path.insert(0, str(ROOT))

from stream2sentence import SentenceSplitter  # noqa: E402

DATA = ROOT / "tests" / "test_data" / "boundary_openings.json"
CUT = "|"
OPTIONAL = "¦"
# The RealtimeTTS speech server's string (speech_server/base.py, engines
# without direct voice control), as of 2026-12-02.
SERVER_DELIMITERS = ".?!;:,\n…)]}。-—"


def parse(annotated):
    text, required, optional = [], set(), set()
    for char in annotated:
        if char == CUT:
            required.add(len(text))
        elif char == OPTIONAL:
            optional.add(len(text))
        else:
            text.append(char)
    text = "".join(text)
    required.discard(len(text))
    optional.discard(len(text))
    return text, required, optional


def stream_cuts(text, language, delimiters):
    kwargs = dict(
        quick_yield_single_sentence_fragment=True,
        quick_yield_for_all_sentences=True,
        quick_yield_every_fragment=True,
        minimum_first_fragment_length=0,
        minimum_sentence_length=10,
        force_first_fragment_after_words=999,
        language=language,
        tokenizer="rule-based",
    )
    if delimiters is not None:
        kwargs["sentence_fragment_delimiters"] = delimiters
    splitter = SentenceSplitter(**kwargs)
    released = []
    for fed, char in enumerate(text, start=1):
        splitter.add(char)
        released.extend((fragment, fed) for fragment in splitter.stream())
    released.extend((fragment, None) for fragment in splitter.flush())

    cuts = {}
    position = 0
    for fragment, fed in released:
        start = text.find(fragment, position)
        if start < 0:
            raise RuntimeError(f"fragment {fragment!r} not found in {text!r}")
        end = start + len(fragment)
        position = end
        if end < len(text.rstrip()):
            cuts[end] = None if fed is None else fed - end
    return [fragment for fragment, _ in released], cuts


def evaluate(languages, delimiters, data_path=DATA):
    data = json.loads(Path(data_path).read_text(encoding="utf-8"))
    results = {}
    for language in languages:
        found = missed = wrong = optional_cuts = 0
        lookahead = []
        errors = []
        for annotated in data[language]:
            text, required, optional = parse(annotated)
            fragments, cuts = stream_cuts(text, language, delimiters)
            hits = required & cuts.keys()
            found += len(hits)
            missed += len(required - cuts.keys())
            bad = cuts.keys() - required - optional
            wrong += len(bad)
            optional_cuts += len(optional & cuts.keys())
            lookahead.extend(cuts[position] for position in hits if cuts[position] is not None)
            if bad or required - cuts.keys():
                errors.append((annotated, fragments))
        results[language] = {
            "found": found,
            "missed": missed,
            "wrong": wrong,
            "optional_cut": optional_cuts,
            "mean_lookahead_chars": round(sum(lookahead) / len(lookahead), 2) if lookahead else None,
            "errors": errors,
        }
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--delimiters", default="server",
                        help="server (RealtimeTTS string), default (SentenceSplitter default), "
                             "all (stream2sentence.FRAGMENT_DELIMITERS if present) or literal characters")
    parser.add_argument("--languages", default="en,zh,ja,de,es,fr,it,pt,ru,ko")
    parser.add_argument("--show-errors", action="store_true")
    parser.add_argument("--data", default=str(DATA), help="annotated JSON file")
    parser.add_argument("--package-root", help="directory holding the stream2sentence package to evaluate")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if args.delimiters == "server":
        delimiters = SERVER_DELIMITERS
    elif args.delimiters == "default":
        delimiters = None
    elif args.delimiters == "all":
        import stream2sentence
        delimiters = stream2sentence.FRAGMENT_DELIMITERS
    else:
        delimiters = args.delimiters

    results = evaluate(args.languages.split(","), delimiters, args.data)
    print("| lang | found | missed | wrong | optional cut | mean lookahead (chars) |")
    print("|---|---|---|---|---|---|")
    totals = [0, 0, 0, 0]
    for language, result in results.items():
        print(f"| {language} | {result['found']} | {result['missed']} | {result['wrong']} | "
              f"{result['optional_cut']} | {result['mean_lookahead_chars']} |")
        for i, key in enumerate(("found", "missed", "wrong", "optional_cut")):
            totals[i] += result[key]
    print(f"| all | {totals[0]} | {totals[1]} | {totals[2]} | {totals[3]} | |")
    if args.show_errors:
        for language, result in results.items():
            for annotated, fragments in result["errors"]:
                print(f"{language}: {annotated}\n    -> {' ‖ '.join(fragments)}")


if __name__ == "__main__":
    main()
