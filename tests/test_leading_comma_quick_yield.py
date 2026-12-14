"""A comma with no text before it, or only closing marks, must not crash quick yield."""
import unittest

from stream2sentence import generate_sentences
from stream2sentence.quick_yield_boundary import REJECT, SPLIT, get_boundary_detector


QUICK_YIELD_MODES = (
    dict(quick_yield_single_sentence_fragment=True),
    dict(quick_yield_for_all_sentences=True),
    dict(quick_yield_every_fragment=True),
)


class LeadingCommaQuickYieldTests(unittest.TestCase):
    def test_comma_after_only_closing_marks_streams_without_error(self):
        # Each comma is the first visible delimiter of a fragment buffer, with
        # nothing or only closing marks in front of it.
        cases = {
            ", hello world.": [", hello world."],
            '"), and more words here.': ['"), and more words here.'],
            "”, she said, “we leave at noon.”": ["”, she said,", "“we leave at noon.”"],
            "Done. ), and then.": ["Done.", "), and then."],
        }
        for text, expected in cases.items():
            for mode in QUICK_YIELD_MODES:
                for chunks in ([text], list(text)):
                    with self.subTest(text=text, mode=mode, streamed=len(chunks) > 1):
                        result = list(generate_sentences(
                            iter(chunks), minimum_first_fragment_length=0, **mode
                        ))
                        self.assertEqual(result, expected)

    def test_comma_without_previous_text_uses_normal_comma_rules(self):
        detector = get_boundary_detector("en", False)
        for buffer in (",", '"),', "”,"):
            with self.subTest(buffer=buffer):
                self.assertEqual(detector.classify(buffer, len(buffer) - 1, " "), SPLIT)

    def test_comma_after_closed_terminal_mark_is_still_rejected(self):
        detector = get_boundary_detector("en", False)
        for buffer in ('"Stop!",', "(Really?),", "Wait.”,"):
            with self.subTest(buffer=buffer):
                self.assertEqual(detector.classify(buffer, len(buffer) - 1, " "), REJECT)


if __name__ == "__main__":
    unittest.main()
