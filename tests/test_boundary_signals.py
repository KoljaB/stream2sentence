"""Prosodic boundary marks across scripts, decided while streaming."""
import json
from pathlib import Path
import unittest

from stream2sentence import (
    FRAGMENT_DELIMITERS,
    SentenceSplitter,
    expand_delimiters,
)

# The RealtimeTTS speech server's delimiter string as of 2026-12-02. It lists
# only western marks plus "。" and "—"; the other scripts' forms must work
# through delimiter expansion.
SERVER_DELIMITERS = ".?!;:,\n…)]}。-—"


def stream(text, language="en", delimiters=SERVER_DELIMITERS):
    """Fragments with the number of characters that had arrived after each cut."""
    splitter = SentenceSplitter(
        quick_yield_single_sentence_fragment=True,
        quick_yield_for_all_sentences=True,
        quick_yield_every_fragment=True,
        minimum_first_fragment_length=0,
        minimum_sentence_length=10,
        force_first_fragment_after_words=999,
        sentence_fragment_delimiters=delimiters,
        language=language,
    )
    released = []
    for fed, char in enumerate(text, start=1):
        splitter.add(char)
        released.extend((fragment, fed) for fragment in splitter.stream())
    released.extend((fragment, None) for fragment in splitter.flush())
    result = []
    position = 0
    for fragment, fed in released:
        start = text.find(fragment, position)
        position = start + len(fragment)
        result.append((fragment, None if fed is None else fed - position))
    return result


def fragments(text, language="en", delimiters=SERVER_DELIMITERS):
    return [fragment for fragment, _ in stream(text, language, delimiters)]


class DelimiterExpansionTest(unittest.TestCase):
    def test_western_marks_enable_other_scripts(self):
        expanded = expand_delimiters(",.!?;:")
        for mark in "，、،。．！？；：":
            self.assertIn(mark, expanded)

    def test_hyphen_or_dash_enables_all_dashes_but_dash_not_hyphen(self):
        self.assertTrue(set("—–―") <= set(expand_delimiters("-")))
        self.assertTrue(set("—–―") <= set(expand_delimiters("—")))
        self.assertNotIn("-", expand_delimiters("—"))

    def test_unlisted_classes_stay_off(self):
        self.assertEqual(expand_delimiters("\n"), "\n")
        self.assertNotIn("，", expand_delimiters(".!?"))

    def test_default_lists_every_script(self):
        for mark in "，、；：！？…—–―":
            self.assertIn(mark, FRAGMENT_DELIMITERS)


class CjkMarksTest(unittest.TestCase):
    def test_chinese_clause_marks_cut_with_server_string(self):
        self.assertEqual(
            fragments("首先，打开设置；然后，点击保存。", "zh"),
            ["首先，", "打开设置；", "然后，", "点击保存。"],
        )

    def test_chinese_comma_after_first_word_is_immediate(self):
        self.assertEqual(stream("好的，我来帮你。", "zh")[0], ("好的，", 0))

    def test_fullwidth_exclamation_and_question_cut_after_one_char(self):
        self.assertEqual(
            stream("当然可以！你想去哪里？", "zh")[0], ("当然可以！", 1)
        )
        self.assertEqual(
            fragments("ありがとうございます！とても助かりました。", "ja"),
            ["ありがとうございます！", "とても助かりました。"],
        )

    def test_japanese_reading_comma(self):
        self.assertEqual(
            fragments("はい、わかりました。", "ja"), ["はい、", "わかりました。"]
        )

    def test_colon_before_quote_and_closing_quote_after_terminal(self):
        self.assertEqual(
            fragments("他说：“明天见！”然后就走了。", "zh"),
            ["他说：", "“明天见！”", "然后就走了。"],
        )

    def test_opening_quote_after_full_stop_starts_next_fragment(self):
        self.assertEqual(fragments("好。“你好”他说。", "zh"), ["好。", "“你好”他说。"])

    def test_fullwidth_number_separators_are_not_cuts(self):
        self.assertEqual(fragments("会议在10：30开始。", "zh"), ["会议在10：30开始。"])
        self.assertEqual(fragments("一共１，０００元。", "zh"), ["一共１，０００元。"])
        self.assertEqual(fragments("价格是３．５元。好的。", "zh"), ["价格是３．５元。", "好的。"])

    def test_ascii_marks_inside_chinese_tokens_are_not_cuts(self):
        self.assertEqual(
            fragments("版本是2.0，时间10:30。", "zh"), ["版本是2.0，", "时间10:30。"]
        )


class AccentedWordAbbreviationTest(unittest.TestCase):
    def test_word_ending_in_accented_letter_ends_a_sentence(self):
        for language, text, first in (
            ("fr", "Pas de problème. Je vérifie.", "Pas de problème."),
            ("fr", "C'est la même. On y va.", "C'est la même."),
            ("fr", "Je ne suis pas sûr. Je vérifie.", "Je ne suis pas sûr."),
            ("de", "Das ist schön. Wir gehen.", "Das ist schön."),
        ):
            with self.subTest(text=text):
                self.assertEqual(fragments(text, language)[0], first)

    def test_real_abbreviation_is_still_not_a_cut(self):
        self.assertEqual(
            fragments("Merci. M. Dupont vous appellera.", "fr"),
            ["Merci.", "M. Dupont vous appellera."],
        )


class DashTest(unittest.TestCase):
    def test_spaced_en_dash_cuts_after_one_char(self):
        self.assertEqual(
            stream("Gute Frage – die Antwort ist nein.", "de")[0], ("Gute Frage –", 1)
        )

    def test_en_dash_range_minus_and_compound_are_not_cuts(self):
        for language, text in (
            ("en", "Pages 10–20 are the key part."),
            ("en", "The team won 3–1 yesterday."),
            ("de", "Es sind –3 Grad heute."),
            ("en", "The Berlin–Paris train is late."),
        ):
            with self.subTest(text=text):
                self.assertEqual(fragments(text, language), [text])

    def test_unspaced_em_dash_after_word_is_immediate(self):
        self.assertEqual(stream("It's fine—really fine.")[0], ("It's fine—", 0))

    def test_doubled_cjk_dashes_are_one_cut(self):
        self.assertEqual(fragments("其实——我也不太确定。", "zh"), ["其实——", "我也不太确定。"])
        self.assertEqual(fragments("実は――私も知りません。", "ja"), ["実は――", "私も知りません。"])

    def test_em_dash_between_years_is_not_a_cut(self):
        self.assertEqual(fragments("From 1990—2000 it grew."), ["From 1990—2000 it grew."])


class EllipsisTest(unittest.TestCase):
    def test_three_dots_before_lowercase_word_is_a_cut(self):
        for language, text, first in (
            ("en", "Let me think... yes, that works.", "Let me think..."),
            ("de", "Lass mich überlegen... ja, klar.", "Lass mich überlegen..."),
            ("ru", "Дай подумать... да, хорошо.", "Дай подумать..."),
        ):
            with self.subTest(text=text):
                self.assertEqual(fragments(text, language)[0], first)

    def test_ellipsis_keeps_following_question_mark(self):
        self.assertEqual(
            fragments("Echt…? Ja, wirklich.", "de"), ["Echt…?", "Ja,", "wirklich."]
        )

    def test_ellipsis_waits_one_char(self):
        self.assertEqual(stream("Hmm… I'm not sure.")[0], ("Hmm…", 1))

    def test_doubled_cjk_ellipsis_is_one_cut(self):
        self.assertEqual(fragments("嗯……这个问题有点复杂。", "zh"), ["嗯……", "这个问题有点复杂。"])
        self.assertEqual(fragments("えっと……確認します。", "ja"), ["えっと……", "確認します。"])

    def test_dots_between_numbers_or_inside_a_token_are_not_cuts(self):
        self.assertEqual(fragments("Count 1...5 slowly."), ["Count 1...5 slowly."])


class PunctuationOnlyFragmentTest(unittest.TestCase):
    def test_russian_attribution_dash_is_not_a_fragment_of_its_own(self):
        result = fragments("«Да», — сказал он, — завтра приду.", "ru")
        self.assertEqual(result, ["«Да»,", "— сказал он,", "— завтра приду."])

    def test_no_released_fragment_is_punctuation_only(self):
        for language, text in (
            ("ru", "Конечно, — ответил он. — Да."),
            ("en", "Wait, — no. Okay."),
            ("zh", "好，——我知道。"),
        ):
            with self.subTest(text=text):
                for fragment in fragments(text, language):
                    self.assertTrue(any(char.isalnum() for char in fragment), fragment)


class OrdinalPeriodTest(unittest.TestCase):
    def test_german_ordinal_date_is_not_a_cut(self):
        for text in (
            "Das Treffen ist am 3. Mai um zehn.",
            "Wir machen das am 24. Dezember.",
            "Er wurde am 1. april geboren.",
        ):
            with self.subTest(text=text):
                self.assertEqual(fragments(text, "de"), [text])

    def test_german_ordinal_prefix_is_held(self):
        self.assertEqual(stream("Ja! Am 3. Mai.", "de")[0][0], "Ja!")

    def test_german_year_or_long_number_still_ends_a_sentence(self):
        self.assertEqual(
            fragments("Das war im Jahr 2024. Dann kam mehr.", "de"),
            ["Das war im Jahr 2024.", "Dann kam mehr."],
        )

    def test_english_number_still_ends_a_sentence(self):
        self.assertEqual(fragments("Pick item 3. Next one."), ["Pick item 3.", "Next one."])


class ClosingQuoteTest(unittest.TestCase):
    def test_german_low_high_quotes(self):
        self.assertEqual(
            fragments("Er sagte: „Ich komme morgen.“ Dann ging er.", "de"),
            ["Er sagte:", "„Ich komme morgen.“", "Dann ging er."],
        )

    def test_german_reversed_guillemets(self):
        self.assertEqual(fragments("»Gut!« Er lachte.", "de"), ["»Gut!«", "Er lachte."])

    def test_french_guillemets_with_no_break_spaces(self):
        self.assertEqual(
            fragments("Il a dit : « Je viens demain. » Puis il est parti.", "fr"),
            ["Il a dit :", "« Je viens demain. »", "Puis il est parti."],
        )

    def test_french_opening_guillemet_after_sentence_is_not_absorbed(self):
        self.assertEqual(
            fragments("C'est fini. « Oui », dit-il.", "fr"),
            ["C'est fini.", "« Oui »,", "dit-il."],
        )

    def test_comma_inside_quotes_keeps_its_closer(self):
        self.assertEqual(
            fragments('He said "Well," and left.'), ['He said "Well,"', "and left."]
        )

    def test_comma_without_quotes_is_still_immediate(self):
        self.assertEqual(stream("Well, I think so.")[0], ("Well,", 0))

    def test_decimal_comma_is_not_a_cut(self):
        self.assertEqual(fragments("Das kostet 3,50 Euro.", "de"), ["Das kostet 3,50 Euro."])


class AnnotatedOpeningsTest(unittest.TestCase):
    """Every annotated cut in the per-language opening sets is found, none is wrong."""

    def check_file(self, name):
        path = Path(__file__).parent / "test_data" / name
        if not path.exists():
            self.skipTest(f"{name} missing")
        data = json.loads(path.read_text(encoding="utf-8"))
        for language, texts in data.items():
            if language.startswith("_"):
                continue
            for annotated in texts:
                text, required, optional = "", set(), set()
                for char in annotated:
                    if char == "|":
                        required.add(len(text))
                    elif char == "¦":
                        optional.add(len(text))
                    else:
                        text += char
                required.discard(len(text))
                cuts = set()
                position = 0
                for fragment in fragments(text, language):
                    position = text.find(fragment, position) + len(fragment)
                    if position < len(text.rstrip()):
                        cuts.add(position)
                with self.subTest(language=language, text=annotated):
                    self.assertEqual(sorted(required - cuts), [], "missed cuts")
                    self.assertEqual(sorted(cuts - required - optional), [], "wrong cuts")

    def test_openings(self):
        self.check_file("boundary_openings.json")


if __name__ == "__main__":
    unittest.main()
