"""Independent time-based streams must retain their own delimiter settings."""

import unittest
from unittest.mock import patch

from stream2sentence import generate_sentences_time_based
import stream2sentence.stream2sentence_time_based as tb


class TimeBasedStreamIsolationTests(unittest.TestCase):
    def collect_interleaved(self, config_a, config_b, chunks_a, chunks_b):
        def stream(chunks, config):
            return generate_sentences_time_based(
                iter(chunks),
                lead_time=0,
                max_wait_for_fragments=[0],
                target_tps=100,
                min_output_lengths=[1],
                deadline_offsets_static=[100],
                include_metadata=True,
                **config,
            )

        # Freeze timing so the tests force fragment output independently of
        # machine speed and compare entire output, including sentence_type.
        with patch.object(tb.time, "time", return_value=1000):
            expected_a = list(stream(chunks_a, config_a))
            expected_b = list(stream(chunks_b, config_b))
            a, b = stream(chunks_a, config_a), stream(chunks_b, config_b)
            actual_a, actual_b = [], []
            for iterator, result in ((a, actual_a), (b, actual_b)):
                result.append(next(iterator))
            for iterator, result in ((a, actual_a), (b, actual_b)):
                result.append(next(iterator))
            actual_a.extend(a)
            actual_b.extend(b)

        self.assertEqual(actual_a, expected_a)
        self.assertEqual(actual_b, expected_b)
        return actual_a, actual_b

    def test_preferred_delimiters_are_local_to_each_stream(self):
        configs = [
            dict(preferred_sentence_fragment_delimiters=[", "],
                 sentence_fragment_delimiters=[": "]),
            dict(preferred_sentence_fragment_delimiters=[": "],
                 sentence_fragment_delimiters=[", "]),
        ]
        chunks = [
            "alpha, beta: keep going ",
            "next, another: keep going ",
            "final word.",
        ]
        for a, b in (configs, configs[::-1]):
            with self.subTest(a=a, b=b):
                output_a, output_b = self.collect_interleaved(a, b, chunks, chunks)
                self.assertNotEqual(output_a[1], output_b[1])

    def test_regular_delimiters_are_local_to_each_stream(self):
        configs = [
            dict(preferred_sentence_fragment_delimiters=[],
                 sentence_fragment_delimiters=[", "]),
            dict(preferred_sentence_fragment_delimiters=[],
                 sentence_fragment_delimiters=[": "]),
        ]
        chunks_a = ["alpha comma, alpha pause ",
                    "next comma, next pause ", "final word."]
        chunks_b = ["beta colon: beta pause ",
                    "next colon: next pause ", "final word."]
        self.collect_interleaved(*configs, chunks_a, chunks_b)

    def test_ignore_prefixes_are_local_to_each_stream(self):
        common = dict(preferred_sentence_fragment_delimiters=[],
                      sentence_fragment_delimiters=[", "])
        deny = dict(common, delimiter_ignore_prefixes=["marker,"])
        allow = dict(common, delimiter_ignore_prefixes=[])
        chunks = ["start here, marker, keep going ",
                  "more here, marker, keep going ", "final word."]
        for a, b in ((deny, allow), (allow, deny)):
            with self.subTest(a=a, b=b):
                output_a, output_b = self.collect_interleaved(a, b, chunks, chunks)
                self.assertNotEqual(output_a[1], output_b[1])


if __name__ == "__main__":
    unittest.main()
