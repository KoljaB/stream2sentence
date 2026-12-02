"""A dotted initialism used as an adjective does not end its sentence.

Found 2026-11-28 in a spoken reply: "Before that he was a U.S. Senator from Illinois ..."
was cut after "U.S." and the speech restarted at "Senator".
"""
import re
import unittest

from stream2sentence import generate_sentences
from stream2sentence.stream2sentence import _rule_based_tokenize_sentences


def _streamed(text, **options):
    pieces = re.findall(r"\s*\S+", text)
    return list(generate_sentences(iter(pieces), tokenizer="rule-based", language="en",
                                   minimum_sentence_length=10, minimum_first_fragment_length=9,
                                   quick_yield_single_sentence_fragment=True,
                                   quick_yield_for_all_sentences=True, **options))


class InitialismBeforeTitleTests(unittest.TestCase):
    def test_office_holder_after_an_initialism_stays_in_the_sentence(self):
        for text in (
            "Before that he was a U.S. Senator from Illinois and a civil rights lawyer.",
            "He was the U.S. Senator from Illinois for years.",
            "She met the U.N. Envoy and two U.S. Representatives yesterday.",
            "The E.U. Commissioner's answer came late.",
            "Three U.K. Diplomats left the country.",
        ):
            with self.subTest(text=text):
                self.assertEqual(_rule_based_tokenize_sentences(text), [text])

    def test_initialism_after_a_word_that_needs_a_noun_stays_in_the_sentence(self):
        for text in (
            "She is a former U.S. Ambassador to France.",
            "He became an E.U. Lawmaker last year.",
            "There is no U.N. Resolution on that.",
            "Every U.S. Governor signed it.",
            "It was another U.K. Record for her.",
        ):
            with self.subTest(text=text):
                self.assertEqual(_rule_based_tokenize_sentences(text), [text])

    def test_a_real_sentence_end_after_an_initialism_still_splits(self):
        cases = (
            ("He lives in the U.S. It is large.", ["He lives in the U.S.", "It is large."]),
            ("She works in Washington D.C. Her brother lives in the U.S. They talk every day.",
             ["She works in Washington D.C.", "Her brother lives in the U.S.", "They talk every day."]),
            ("They moved to the U.K. Nothing was the same.", ["They moved to the U.K.", "Nothing was the same."]),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(_rule_based_tokenize_sentences(text), expected)

    def test_streamed_reply_is_not_cut_after_the_initialism(self):
        text = ("Barack Obama was the 44th president of the United States, serving two terms from "
                "2009 to 2017. Before that he was a U.S. Senator from Illinois and a civil rights lawyer.")
        fragments = _streamed(text)
        self.assertFalse(any(fragment.rstrip().endswith("U.S.") for fragment in fragments), fragments)
        self.assertEqual(fragments[-1], "Before that he was a U.S. Senator from Illinois and a civil rights lawyer.")

    def test_streamed_text_that_ends_with_the_initialism_is_released(self):
        fragments = _streamed("My cousin spent ten years living in the U.S.")
        self.assertEqual(" ".join(fragments), "My cousin spent ten years living in the U.S.")


if __name__ == "__main__":
    unittest.main()
