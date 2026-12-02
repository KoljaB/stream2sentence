"""
Real-time processing and delivery of sentences
from a continuous stream of characters or text chunks
"""

import collections
import functools
import importlib
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import (
    AsyncIterable,
    AsyncIterator,
    Awaitable,
    Callable,
    Concatenate,
    Iterable,
    Iterator,
    Optional,
    ParamSpec,
)

import emoji

from stream2sentence.quick_yield_boundary import (
    FRAGMENT_DELIMITERS,
    HOLD,
    REJECT,
    SENTENCE_DELIMITERS,
    SPLIT,
    expand_delimiters,
    get_boundary_detector,
    terminal_run_end,
)

current_tokenizer = "rule-based"
current_language = "en"
_stanza_pipelines = {}
_stanza_lock = threading.Lock()
nltk_initialized = False

_QUICK_YIELD_TERMINATORS = ".?!。！？؟।۔．｡﹗﹖…⋯‥"
_RULE_BASED_SENTENCE_TERMINATORS = frozenset(".?!。！？؟।۔．｡﹗﹖")

_CJK_CLOSING_MARKS = "」』）】〕》〉"
_QUICK_YIELD_CLOSING_MARKS = "\"')]}”’»›" + _CJK_CLOSING_MARKS
_QUICK_YIELD_PRE_TERMINAL_CLOSING_MARKS = ")]}"


@dataclass(frozen=True)
class AvailableTextRun:
    """A contiguous snapshot of text the producer already has available.

    Producers should bound snapshot size without waiting for future input.
    Consecutive pieces of one snapshot can share a run_id; a new snapshot
    gets a new id. The id is metadata, not an instruction to wait for a run
    to finish. Plain strings keep their existing streaming behavior.
    """

    text: str
    run_id: int


def _normalize_tokenizer(tokenizer: str) -> str:
    tokenizer = (tokenizer or "rule-based").lower().replace("_", "-")
    if tokenizer in {"rule-based", "rules"}:
        return "rule-based"
    if tokenizer in {
        "consensus",
        "nltk+rule-based",
        "nltk-rule-based",
        "nltk+rules",
        "nltk-rules",
    }:
        return "nltk+rule-based"
    return tokenizer


def _load_optional_dependency(module_name: str, extra: str, tokenizer: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name != module_name:
            raise
        raise ModuleNotFoundError(
            f'The "{tokenizer}" tokenizer requires the optional dependency '
            f'"{module_name}". Install it with '
            f'`pip install "stream2sentence[{extra}]"`.'
        ) from exc


def initialize_nltk(language: str = "en", debug=False):
    """
    Initializes NLTK by downloading required data for sentence tokenization.
    """
    global nltk_initialized
    if nltk_initialized:
        return

    logging.info("Initializing NLTK Tokenizer")

    nltk = _load_optional_dependency("nltk", "nltk", "nltk")

    try:
        nltk.data.find("tokenizers/punkt_tab")
    except LookupError:
        if not nltk.download("punkt_tab", quiet=not debug):
            raise RuntimeError("Could not download nltk punkt_tab data")
        nltk.data.find("tokenizers/punkt_tab")
    nltk_initialized = True


def initialize_stanza(language: str = "en", offline=False):
    """Return the cached Stanza pipeline for this language.

    Construction is serialized so simultaneous requests do not download or
    initialize the same model twice. Failed initialization is never cached.
    """
    with _stanza_lock:
        if language not in _stanza_pipelines:
            stanza = _load_optional_dependency("stanza", "stanza", "stanza")
            if not offline:
                stanza.download(language)
            pipeline = stanza.Pipeline(language, download_method=None)
            _stanza_pipelines[language] = pipeline
        return _stanza_pipelines[language]


def _remove_links(text: str) -> str:
    """
    Removes any links from the input text.

    Args:
        text (str): Input text

    Returns:
        str: Text with links removed
    """
    # A link runs to the next whitespace, but punctuation at its end belongs
    # to the sentence (a full stop, or the bracket around the link), unless
    # it closes a bracket opened inside the link, as in Wikipedia URLs.
    # Non-ASCII characters, pipes and backticks also end a link, because text
    # after it may have no space, as in Chinese, Japanese or Markdown tables.
    stop = r"\s<>\"()|`\x80-\U0010FFFF"
    bracketed = rf"\([^{stop}]*\)"
    pattern = (
        rf"http[s]?://(?:{bracketed}|[^{stop}])*"
        rf"(?:{bracketed}|[^{stop}'.,;:!?\[\]{{}}])"
    )

    return re.sub(pattern, "", text)


def _remove_emojis(text: str) -> str:
    """
    Removes emojis from the input text.

    Args:
        text (str): Input text

    Returns:
        str: Text with emojis removed
    """
    return emoji.replace_emoji(text, "")


def _generate_characters_from_chunk(
    chunk: str, log_characters: bool = False
) -> Iterator[str]:
    """
    Generates individual characters from a text.

    Args:
        chunk (str): Input text
        log_characters (bool): Whether to log the characters to the console

    Yields:
        Individual characters from the text
    """
    for char in chunk:
        if log_characters:
            print(char, end="", flush=True)
        yield char


def _clean_text(
    text: str,
    cleanup_text_links: bool = False,
    cleanup_text_emojis: bool = False,
    strip_text: bool = True,
) -> str:
    """
    Cleans the text by removing links and emojis.

    Args:
        text (str): Input text
        cleanup_text_links (boolean, optional): Remove non-desired links from
          the stream.
        cleanup_text_emojis (boolean, optional): Remove non-desired emojis
          from the stream.

    Returns:
        str: Cleaned text
    """
    if cleanup_text_links:
        text = _remove_links(text)
    if cleanup_text_emojis:
        text = _remove_emojis(text)
    if strip_text:
        text = text.strip()
    return text


def _tokenize_sentences(
    text: str,
    tokenize_sentences=None,
    tokenizer: Optional[str] = None,
    language: Optional[str] = None,
    never_split_numbers: bool = False,
) -> list[str]:
    """
    Tokenizes sentences from the input text.

    Args:
        text (str): Input text
        tokenize_sentences (Callable, optional): A function that tokenizes
          sentences from the input text. Defaults to None.

    Yields:
        Iterator[str]: An iterator of sentences
    """
    if tokenize_sentences:
        sentences = list(tokenize_sentences(text))
    else:
        nlp_start_time = time.time()
        tokenizer = _normalize_tokenizer(tokenizer or current_tokenizer)
        language = language or current_language

        if tokenizer == "nltk":
            nltk = _load_optional_dependency("nltk", "nltk", "nltk")
            sentences = nltk.tokenize.sent_tokenize(text)
        elif tokenizer == "rule-based":
            sentences = _rule_based_tokenize_sentences(
                text,
                language,
                never_split_numbers=never_split_numbers,
            )
        elif tokenizer == "nltk+rule-based":
            sentences = _nltk_rule_based_tokenize_sentences(
                text,
                language,
                never_split_numbers=never_split_numbers,
            )
        elif tokenizer == "stanza":
            doc = initialize_stanza(language)(text)
            sentences = [sentence.text for sentence in doc.sentences]
        else:
            raise ValueError(f"Unknown tokenizer: {tokenizer}")
        nlp_end_time = time.time()
        logging.debug("Time to split sentences: " f"{nlp_end_time - nlp_start_time}")
    return sentences


def _sentence_separators(text: str, sentences: list[str]) -> list[str]:
    """Separator to put before each sentence when joining it to the previous
    one: "" where ``text`` has nothing between them (Chinese and Japanese after
    。 or ！), otherwise " " as before. Sentences are located in order, so a
    repeated sentence is matched at its own position."""
    separators = []
    position = 0
    for sentence in sentences:
        start = text.find(sentence, position)
        if start < 0:
            separators.append(" ")
            continue
        separators.append("" if start == position and separators else " ")
        position = start + len(sentence)
    return separators


def _rule_based_tokenize_sentences(
    text: str,
    language: str = "en",
    never_split_numbers: bool = False,
) -> list[str]:
    detector = get_boundary_detector(language, never_split_numbers)
    sentence_terminators = _RULE_BASED_SENTENCE_TERMINATORS
    sentences = []
    start = 0
    index = 0

    while index < len(text):
        char = text[index]
        if char not in sentence_terminators:
            index += 1
            continue

        segment = text[start:]
        next_char = text[index + 1] if index + 1 < len(text) else None
        action = detector.classify(segment, index - start, next_char)
        if action != SPLIT:
            index += 1
            continue

        end, _settled = terminal_run_end(text, index)

        sentence = text[start:end].strip()
        if sentence:
            sentences.append(sentence)

        while end < len(text) and text[end].isspace():
            end += 1

        start = end
        index = end

    tail = text[start:].strip()
    if tail:
        sentences.append(tail)

    return sentences


def _sentence_boundary_offsets(text: str, sentences: list[str]) -> list[int]:
    offsets = []
    search_start = 0

    for sentence in sentences[:-1]:
        sentence = sentence.strip()
        if not sentence:
            continue

        while search_start < len(text) and text[search_start].isspace():
            search_start += 1

        match_start = text.find(sentence, search_start)
        if match_start < 0:
            return []

        boundary = match_start + len(sentence)
        offsets.append(boundary)
        search_start = boundary

    return offsets


def _sentences_from_boundary_offsets(text: str, offsets: list[int]) -> list[str]:
    sentences = []
    start = 0

    for offset in offsets:
        sentence = text[start:offset].strip()
        if sentence:
            sentences.append(sentence)
        start = offset

    tail = text[start:].strip()
    if tail:
        sentences.append(tail)

    return sentences


def _nltk_cannot_see_boundary(
    text: str, offset: int, nltk_terminators: tuple[str, ...]
) -> bool:
    """Allow rule-based boundaries outside Punkt's supported context.

    The rule-based detector supplies abbreviation and numeric guards. Inspect
    the whole terminal sequence (including ?!) rather than treating its final
    punctuation mark as the preceding word. Keep ordinary unspaced ASCII text
    and boundaries before CJK closing brackets subject to consensus.
    """
    end = offset
    while end > 0 and text[end - 1] in _QUICK_YIELD_CLOSING_MARKS:
        if text[end - 1] in _CJK_CLOSING_MARKS:
            return False
        end -= 1
    start = end
    while start > 0 and text[start - 1] in _RULE_BASED_SENTENCE_TERMINATORS:
        start -= 1
    if start == 0 or start == end:
        return False

    next_char = text[offset:offset + 1]
    if next_char and next_char in _CJK_CLOSING_MARKS:
        return False
    if any(char not in nltk_terminators for char in text[start:end]):
        return True
    return bool(next_char) and not next_char.isspace() and (
        not text[start - 1].isascii() or not next_char.isascii()
    )


def _nltk_rule_based_tokenize_sentences(
    text: str,
    language: str = "en",
    never_split_numbers: bool = False,
) -> list[str]:
    nltk = _load_optional_dependency("nltk", "nltk", "nltk+rule-based")
    nltk_sentences = nltk.tokenize.sent_tokenize(text)
    rule_based_sentences = _rule_based_tokenize_sentences(
        text,
        language,
        never_split_numbers=never_split_numbers,
    )
    nltk_offsets = set(_sentence_boundary_offsets(text, nltk_sentences))
    rule_based_offsets = set(_sentence_boundary_offsets(text, rule_based_sentences))
    detector = get_boundary_detector(language, never_split_numbers)
    nltk_terminators = nltk.tokenize.punkt.PunktLanguageVars.sent_end_chars
    override_offsets = {
        offset for offset in rule_based_offsets - nltk_offsets
        if detector.is_high_confidence_sentence_boundary(text, offset - 1)
        or _nltk_cannot_see_boundary(text, offset, nltk_terminators)
    }
    consensus_offsets = sorted((nltk_offsets & rule_based_offsets) | override_offsets)

    return _sentences_from_boundary_offsets(text, consensus_offsets)


def init_tokenizer(tokenizer: str, language: str = "en", offline=False, debug=False):
    """
    Initializes the sentence tokenizer.
    """
    global current_language, current_tokenizer
    tokenizer = _normalize_tokenizer(tokenizer)
    current_tokenizer = tokenizer
    current_language = language

    if tokenizer == "nltk":
        initialize_nltk(language, debug)
    elif tokenizer == "stanza":
        initialize_stanza(language, offline=offline)
    elif tokenizer == "rule-based":
        return
    elif tokenizer == "nltk+rule-based":
        initialize_nltk(language, debug)
        return
    else:
        raise ValueError(f"Unknown tokenizer: {tokenizer}")


async def generate_sentences_async(
    generator: AsyncIterable[str | AvailableTextRun],
    context_size: int = 12,
    context_size_look_overhead: int = 12,
    minimum_sentence_length: int = 10,
    minimum_first_fragment_length=10,
    minimum_later_fragment_length=0,
    quick_yield_single_sentence_fragment: bool = False,
    quick_yield_for_all_sentences: bool = False,
    quick_yield_every_fragment: bool = False,
    cleanup_text_links: bool = False,
    cleanup_text_emojis: bool = False,
    tokenize_sentences=None,
    tokenizer: str = "rule-based",
    language: str = "en",
    log_characters: bool = False,
    sentence_fragment_delimiters: str = FRAGMENT_DELIMITERS,
    full_sentence_delimiters: str = SENTENCE_DELIMITERS,
    force_first_fragment_after_words=30,
    filter_first_non_alnum_characters: bool = False,
    debug=False,
    auto_context: bool = False,
    never_split_numbers: bool = False,
    fragment_lookahead_words: int = 0,
) -> AsyncIterator[str]:
    """
    Generates well-formed sentences from a stream of characters or text chunks
      provided by an input generator.

    Args:
        generator (AsyncIterable[str | AvailableTextRun]): Text chunks, or
          explicitly marked snapshots of text already available. Snapshots
          keep later complete sentences together after the first quick
          fragment. Producers must not wait to fill a snapshot. Later sentences
          may still await normal sentence-end confirmation or end of stream.
        context_size (int): The number of characters used to establish context
          for sentence boundary detection. A larger context improves the
          accuracy of detecting sentence boundaries.
          Default is 12 characters.
        context_size_look_overhead: The number of characters to look
          over the context_size boundaries to detect sentence splitting
          characters (improves sentence detection).
        minimum_sentence_length (int): The minimum number of characters a
          sentence must have. If a sentence is shorter, it will be
          concatenated with the following one, improving the overall
          readability. This parameter does not apply to the first sentence
          fragment, which is governed by `minimum_first_fragment_length`.
          Default is 10 characters.
        minimum_first_fragment_length (int): The minimum number of characters
          required for the first sentence fragment before yielding.
          Default is 10 characters.
        minimum_later_fragment_length (int): Once something has been yielded,
          a quick fragment that ends inside a sentence (on a comma, semicolon,
          colon, dash or bracket) needs at least this many characters. The
          first output of a stream is cut early so speech can start; after
          that every cut inside a sentence costs prosody, because each
          fragment is synthesized on its own. Sentence ends are not affected.
          With 80, a later sentence is yielded whole unless it runs past 80
          characters, and then it is cut at the first such mark after them.
          0 (default) keeps `minimum_first_fragment_length` for every fragment.
        quick_yield_single_sentence_fragment (bool): If set to True, the
          generator will yield the first sentence first fragment as quickly as
          possible. This is particularly useful for real-time applications
          such as speech synthesis.
        quick_yield_for_all_sentences (bool): If set to True, the
          generator will yield every sentence first fragment as quickly as
          possible (not only the first sentence first fragment)
        quick_yield_every_fragment (bool): If set to True, the
          generator not only yield every sentence first fragment, but also every
          following fragment.
        cleanup_text_links (bool): If True, removes hyperlinks from the text
          stream to ensure clean output.
        cleanup_text_emojis (bool): If True, filters out emojis from the text
          stream for clear textual content.
        tokenize_sentences (Callable): A function that tokenizes sentences
          from the input text. Defaults to None.
        tokenizer (str): The tokenizer to use for sentence tokenization.
          Default is "rule-based". Can be "nltk", "stanza", "rule-based", or
          "nltk+rule-based". The "nltk+rule-based" tokenizer splits at
          boundaries accepted by both NLTK and the rule-based tokenizer, plus
          rule-based boundaries promoted by high-confidence local checks.
        language (str): The language to use for sentence tokenization.
          Default is "en". Use a Stanza language code such as "en" or "zh".
        log_characters (bool): If True, logs each character to the console as
          they are processed.
        sentence_fragment_delimiters (str): A string of characters that are
          considered sentence fragment delimiters. Default is
          stream2sentence.FRAGMENT_DELIMITERS (every script's marks). Each
          listed mark also enables its other scripts' forms: "," adds
          "，" "、" "،", "." adds "。" "．", "-" adds the dashes "—" "–" "―".
        full_sentence_delimiters (str): A string of characters that are
          considered full sentence delimiters. Default is
          stream2sentence.SENTENCE_DELIMITERS; expanded the same way.
        force_first_fragment_after_words (int): The number of words after
          which the first sentence fragment is forced to be yielded.
          Default is 30 words.
        filter_first_non_alnum_characters (bool): If True, removes leading
          non-alphanumeric characters from every emitted sentence or fragment
          after other text cleanup. Outputs without alphanumeric characters
          are omitted. Leading signs, currency symbols, and opening quotes
          are removed; normalize meaningful prefixes first, e.g. -3 to
          minus 3. Default is False.
        debug (bool): If True, enables debug mode for logging.
        auto_context (bool): If True, safe sentence boundaries may be yielded
          before the full context_size delay when the boundary detector and
          tokenizer agree. Default is False.
        never_split_numbers (bool): If True, bare integer tokens ending in a
          period, such as "1.", are treated as non-sentence boundaries.
          Default is False.
        fragment_lookahead_words (int): Number of completed words to observe
          before a quick-yield fragment delimiter becomes eligible. Once the
          threshold is reached, a confirmed full-sentence boundary is preferred
          over an earlier soft delimiter such as a comma. Streams ending before
          the threshold are flushed normally. Default is 0, which preserves
          immediate quick-yield behavior.

    Yields:
        Iterator[str]: An iterator of complete sentences constructed from the
          input text stream. Each yielded sentence meets the specified minimum
          length requirements and is cleaned up if specified.

    The function maintains a buffer to accumulate text chunks and applies
      natural language processing to detect sentence boundaries.
      It employs various heuristics, such as minimum sentence length and
      sentence delimiters, to ensure the quality of the output sentences.
      The function also provides options to clean up the text stream,
      making it versatile for different types of text processing applications.
    """
    sentence_splitter = SentenceSplitter(
        context_size=context_size,
        context_size_look_overhead=context_size_look_overhead,
        minimum_sentence_length=minimum_sentence_length,
        minimum_first_fragment_length=minimum_first_fragment_length,
        minimum_later_fragment_length=minimum_later_fragment_length,
        quick_yield_single_sentence_fragment=quick_yield_single_sentence_fragment,
        quick_yield_for_all_sentences=quick_yield_for_all_sentences,
        quick_yield_every_fragment=quick_yield_every_fragment,
        auto_context=auto_context,
        never_split_numbers=never_split_numbers,
        fragment_lookahead_words=fragment_lookahead_words,
        cleanup_text_links=cleanup_text_links,
        cleanup_text_emojis=cleanup_text_emojis,
        tokenize_sentences=tokenize_sentences,
        tokenizer=tokenizer,
        language=language,
        log_characters=log_characters,
        sentence_fragment_delimiters=sentence_fragment_delimiters,
        full_sentence_delimiters=full_sentence_delimiters,
        force_first_fragment_after_words=force_first_fragment_after_words,
        filter_first_non_alnum_characters=filter_first_non_alnum_characters,
        debug=debug,
    )

    if log_characters:
        print("Stream: ", end="", flush=True)

    async for chunk in generator:
        sentence_splitter.add(chunk)
        for sentence in sentence_splitter.stream():
            yield sentence

    if log_characters:
        print()

    for sentence in sentence_splitter.flush():
        yield sentence


def _await_sync(f: Awaitable[str]) -> str:
    gen = f.__await__()
    try:
        next(gen)
        raise RuntimeError(f"{f} failed to be synchronous")
    except StopIteration as e:
        return e.value


def _async_iter_to_sync(f: AsyncIterator[str]) -> Iterator[str]:
    try:
        while True:
            yield _await_sync(f.__anext__())
    except StopAsyncIteration:
        return


P = ParamSpec("P")


def _dowrap(
    f: Callable[Concatenate[AsyncIterable[str | AvailableTextRun], P], AsyncIterator[str]]
) -> Callable[Concatenate[Iterable[str | AvailableTextRun], P], Iterator[str]]:
    @functools.wraps(f)
    def inner(generator: Iterable[str | AvailableTextRun], *args: P.args, **kwargs: P.kwargs):
        async def gen_wrap():
            for x in generator:
                yield x

        return _async_iter_to_sync(f(gen_wrap(), *args, **kwargs))

    return inner


generate_sentences = _dowrap(generate_sentences_async)
generate_sentences.__name__ = "generate_sentences"
generate_sentences.__qualname__ = "generate_sentences"


class SentenceSplitter:
    def __init__(
        self,
        context_size: int = 12,
        context_size_look_overhead: int = 12,
        minimum_sentence_length: int = 10,
        minimum_first_fragment_length=10,
    minimum_later_fragment_length=0,
        quick_yield_single_sentence_fragment: bool = False,
        quick_yield_for_all_sentences: bool = False,
        quick_yield_every_fragment: bool = False,
        cleanup_text_links: bool = False,
        cleanup_text_emojis: bool = False,
        tokenize_sentences=None,
        tokenizer: str = "rule-based",
        language: str = "en",
        log_characters: bool = False,
        sentence_fragment_delimiters: str = FRAGMENT_DELIMITERS,
        full_sentence_delimiters: str = SENTENCE_DELIMITERS,
        force_first_fragment_after_words=30,
        filter_first_non_alnum_characters: bool = False,
        debug=False,
        auto_context: bool = False,
        never_split_numbers: bool = False,
        fragment_lookahead_words: int = 0,
    ):
        """
        Generates well-formed sentences from a stream of characters or text chunks
        provided by an input generator.

        Args:
            context_size (int): The number of characters used to establish context
            for sentence boundary detection. A larger context improves the
            accuracy of detecting sentence boundaries.
            Default is 12 characters.
            context_size_look_overhead: The number of characters to look
            over the context_size boundaries to detect sentence splitting
            characters (improves sentence detection).
            minimum_sentence_length (int): The minimum number of characters a
            sentence must have. If a sentence is shorter, it will be
            concatenated with the following one, improving the overall
            readability. This parameter does not apply to the first sentence
            fragment, which is governed by `minimum_first_fragment_length`.
            Default is 10 characters.
            minimum_first_fragment_length (int): The minimum number of characters
            required for the first sentence fragment before yielding.
            Default is 10 characters.
            minimum_later_fragment_length (int): Once something has been yielded,
            a quick fragment that ends inside a sentence (on a comma, semicolon,
            colon, dash or bracket) needs at least this many characters.
            Sentence ends are not affected. 0 (default) keeps
            `minimum_first_fragment_length` for every fragment.
            quick_yield_single_sentence_fragment (bool): If set to True, the
            generator will yield the first sentence first fragment as quickly as
            possible. This is particularly useful for real-time applications
            such as speech synthesis.
            quick_yield_for_all_sentences (bool): If set to True, the
            generator will yield every sentence first fragment as quickly as
            possible (not only the first sentence first fragment)
            quick_yield_every_fragment (bool): If set to True, the
            generator not only yield every sentence first fragment, but also every
            following fragment.
            cleanup_text_links (bool): If True, removes hyperlinks from the text
            stream to ensure clean output.
            cleanup_text_emojis (bool): If True, filters out emojis from the text
            stream for clear textual content.
            tokenize_sentences (Callable): A function that tokenizes sentences
            from the input text. Defaults to None.
            tokenizer (str): The tokenizer to use for sentence tokenization.
            Default is "rule-based". Can be "nltk", "stanza", "rule-based", or
            "nltk+rule-based". The "nltk+rule-based" tokenizer splits at
            boundaries accepted by both NLTK and the rule-based tokenizer, plus
            rule-based boundaries promoted by high-confidence local checks.
            language (str): The language to use for sentence tokenization.
            Default is "en". Use a Stanza language code such as "en" or "zh".
            log_characters (bool): If True, logs each character to the console as
            they are processed.
            sentence_fragment_delimiters (str): A string of characters that are
            considered sentence fragment delimiters. Default is
          stream2sentence.FRAGMENT_DELIMITERS (every script's marks). Each
          listed mark also enables its other scripts' forms: "," adds
          "，" "、" "،", "." adds "。" "．", "-" adds the dashes "—" "–" "―".
            full_sentence_delimiters (str): A string of characters that are
            considered full sentence delimiters. Default is
          stream2sentence.SENTENCE_DELIMITERS; expanded the same way.
            force_first_fragment_after_words (int): The number of words after
            which the first sentence fragment is forced to be yielded.
            Default is 30 words.
            filter_first_non_alnum_characters (bool): If True, removes leading
            non-alphanumeric characters from every emitted sentence or fragment
            after other text cleanup. Outputs without alphanumeric characters
            are omitted. Leading signs, currency symbols, and opening quotes
            are removed; normalize meaningful prefixes first, e.g. -3 to
            minus 3. Default is False.
            debug (bool): If True, enables debug mode for logging.
            auto_context (bool): If True, safe sentence boundaries may be
            yielded before the full context_size delay when the boundary detector
            and tokenizer agree. Default is False.
            never_split_numbers (bool): If True, bare integer tokens ending in a
            period, such as "1.", are treated as non-sentence boundaries.
            Default is False.
            fragment_lookahead_words (int): Number of completed words to observe
            before a quick-yield fragment delimiter becomes eligible. Once the
            threshold is reached, a confirmed full-sentence boundary is preferred
            over an earlier soft delimiter such as a comma. Streams ending before
            the threshold are flushed normally. Default is 0, which preserves
            immediate quick-yield behavior.

        Yields:
            Iterator[str]: An iterator of complete sentences constructed from the
            input text stream. Each yielded sentence meets the specified minimum
            length requirements and is cleaned up if specified.

        The function maintains a buffer to accumulate text chunks and applies
        natural language processing to detect sentence boundaries.
        It employs various heuristics, such as minimum sentence length and
        sentence delimiters, to ensure the quality of the output sentences.
        The function also provides options to clean up the text stream,
        making it versatile for different types of text processing applications.
        """

        tokenizer = _normalize_tokenizer(tokenizer)
        init_tokenizer(tokenizer, language, debug=debug)

        if fragment_lookahead_words < 0:
            raise ValueError("fragment_lookahead_words must be non-negative")

        self.input_buffer = collections.deque[str | AvailableTextRun]()
        self._reset_stream_state()

        # Adjust quick yield flags based on settings
        if quick_yield_every_fragment:
            quick_yield_for_all_sentences = True

        if quick_yield_for_all_sentences:
            quick_yield_single_sentence_fragment = True

        self.context_size = context_size
        self.context_size_look_overhead = context_size_look_overhead
        self.minimum_sentence_length = minimum_sentence_length
        self.minimum_first_fragment_length = minimum_first_fragment_length
        self.minimum_later_fragment_length = max(0, int(minimum_later_fragment_length or 0))
        self.quick_yield_single_sentence_fragment = quick_yield_single_sentence_fragment
        self.quick_yield_for_all_sentences = quick_yield_for_all_sentences
        self.quick_yield_every_fragment = quick_yield_every_fragment
        self.auto_context = auto_context
        self.never_split_numbers = never_split_numbers
        self.cleanup_text_links = cleanup_text_links
        self.cleanup_text_emojis = cleanup_text_emojis
        self.tokenize_sentences = tokenize_sentences
        self.tokenizer = tokenizer
        self.language = language
        self.quick_yield_boundary_detector = get_boundary_detector(
            language,
            never_split_numbers,
        )
        self.log_characters = log_characters
        # Each listed mark also stands for its other scripts' forms
        # ("," for "，" and "、"; "-" for the dashes "—" "–" "―").
        self.sentence_fragment_delimiters = expand_delimiters(sentence_fragment_delimiters)
        self.full_sentence_delimiters = expand_delimiters(full_sentence_delimiters)
        self.force_first_fragment_after_words = force_first_fragment_after_words
        self.fragment_lookahead_words = fragment_lookahead_words
        self.filter_first_non_alnum_characters = filter_first_non_alnum_characters
        self.debug = debug

    def _reset_stream_state(self):
        """Clear text and boundary state while retaining configuration."""
        self.buffer = ""
        self._active_input_chunk = None
        self._active_input_remaining_start = 0
        self._buffer_has_rule_terminator = False
        self.is_first_sentence = True
        # True once this stream has yielded anything: from then on a cut inside a
        # sentence needs minimum_later_fragment_length characters.
        self._has_yielded = False
        # Keep metadata on queued chunks until they are consumed. A cached
        # lookahead decision applies only to the current unconsumed text;
        # adding input or consuming a sentence/fragment invalidates it.
        self._available_run_id = None
        self._available_run_quick_yield = False
        self._available_run_quick_yield_allowed = None
        self._available_run_spans = None
        self._available_run_buffer_offset = 0
        self._available_run_chunk = None
        self._available_run_remaining_start = 0
        self.word_count = 0  # Initialize word count
        self.last_delimiter_position = -1  # Position of last full sentence delimiter
        self.pending_quick_yield_boundary = None
        self.preferred_quick_yield_boundaries = []
        self.fallback_quick_yield_boundaries = []

    def add(self, chunk: str | AvailableTextRun):
        """Queue a text chunk or an already-available snapshot for stream()."""
        self.input_buffer.append(chunk)
        self._invalidate_available_run_lookahead()

    def _invalidate_available_run_lookahead(self):
        self._available_run_quick_yield_allowed = None
        self._available_run_spans = None
        self._available_run_buffer_offset = 0

    def _consume_available_run_prefix(self, length):
        self._available_run_quick_yield_allowed = None
        self._available_run_buffer_offset += length

    def _prepare_available_run_lookahead(self):
        remaining_parts = []
        if self._available_run_chunk is not None:
            remaining_parts.append(
                self._available_run_chunk[self._available_run_remaining_start:]
            )
        # Only contiguous pieces of this snapshot are eligible. A later
        # marker must never change an earlier plain string's policy.
        for queued in self.input_buffer:
            if (not isinstance(queued, AvailableTextRun)
                    or queued.run_id != self._available_run_id):
                break
            remaining_parts.append(queued.text)
        candidate = self.buffer + "".join(remaining_parts)
        sentences = _tokenize_sentences(
            candidate,
            self.tokenize_sentences,
            self.tokenizer,
            self.language,
            self.never_split_numbers,
        )
        sentences = [sentence.strip() for sentence in sentences if sentence.strip()]
        spans = collections.deque()
        search_start = 0
        for index, sentence in enumerate(sentences):
            start = candidate.find(sentence, search_start)
            if start < 0 or candidate[search_start:start].strip():
                # A custom tokenizer may rewrite text. Without reliable
                # source offsets, preserve ordinary quick yielding.
                spans.clear()
                break
            end = start + len(sentence)
            terminal = sentence.rstrip(_QUICK_YIELD_CLOSING_MARKS)
            complete = bool(terminal and terminal[-1] in self.full_sentence_delimiters)
            if complete and index == len(sentences) - 1:
                # Tokenizers also return an unfinished final tail. A trailing
                # dot in 'Dr.' or '1.' alone is not proof of a complete sentence.
                position = len(terminal) - 1
                next_char = sentence[position + 1] if position + 1 < len(sentence) else None
                complete = self.quick_yield_boundary_detector.classify(
                    sentence, position, next_char, allow_terminal_end=True,
                ) == SPLIT
            spans.append((end, complete))
            search_start = end
        if candidate[search_start:].strip():
            spans.clear()
        self._available_run_spans = spans
        self._available_run_buffer_offset = 0

    def _available_run_allows_quick_yield(self):
        # An explicit request for every fragment takes precedence over the
        # optional already-available sentence optimization.
        if self.quick_yield_every_fragment:
            return True
        if self._available_run_id is None or not self._available_run_quick_yield:
            return True
        if self._available_run_quick_yield_allowed is not None:
            return self._available_run_quick_yield_allowed
        if self._available_run_spans is None:
            self._prepare_available_run_lookahead()
        # Tokenize the snapshot once, then advance through its sentence ends.
        # Re-evaluating a sentence must not rescan the entire remaining run.
        spans = self._available_run_spans
        offset = self._available_run_buffer_offset
        while spans and spans[0][0] <= offset:
            spans.popleft()
        allowed = True
        if spans:
            end, complete = spans[0]
            allowed = not complete or end <= offset + len(self.buffer.rstrip())
        self._available_run_quick_yield_allowed = allowed
        return allowed

    def _has_speakable_text(self, boundary_end=None):
        """A fragment of punctuation only (", —" then "—", "……") is never released."""
        text = self.buffer if boundary_end is None else self.buffer[:boundary_end + 1]
        return any(char.isalnum() for char in text)

    def _too_short_for_later_fragment(self, boundary_position):
        """True when a cut at this mark would be an early cut inside a later sentence.

        Only marks that do not end a sentence count (comma, semicolon, colon, dash,
        bracket), and only after the stream's first output.
        """
        return (
            self.minimum_later_fragment_length > 0
            and self._has_yielded
            and not self._is_quick_yield_terminal(boundary_position)
            and boundary_position + 1 <= self.minimum_later_fragment_length
        )

    def _quick_yield_boundary_end(self, boundary_position):
        if self._is_quick_yield_terminal(boundary_position):
            # The run with its closing quotes; a quote whose role is not yet
            # known counts as part of it, so the cut waits for the next char.
            end, _settled = terminal_run_end(self.buffer, boundary_position)
            return end - 1
        boundary_end = boundary_position
        while (
            boundary_end + 1 < len(self.buffer)
            and self.buffer[boundary_end + 1] in _QUICK_YIELD_CLOSING_MARKS
        ):
            boundary_end += 1
        return boundary_end

    def _has_quick_yield_lookahead(self, boundary_position):
        return self._quick_yield_boundary_end(boundary_position) < len(self.buffer) - 1

    def _is_quick_yield_terminal(self, boundary_position):
        return self.buffer[boundary_position] in _QUICK_YIELD_TERMINATORS

    def _is_quick_yield_pre_terminal_closing_mark(self, boundary_position):
        return self.buffer[boundary_position] in _QUICK_YIELD_PRE_TERMINAL_CLOSING_MARKS

    def _remember_quick_yield_boundary(
        self,
        boundary_position,
        boundary_end=None,
    ):
        if boundary_end is None:
            boundary_end = self._quick_yield_boundary_end(boundary_position)

        if boundary_end + 1 <= self.minimum_first_fragment_length:
            return
        if self._too_short_for_later_fragment(boundary_position):
            return
        if not self._has_speakable_text(boundary_end):
            return

        if self.buffer[boundary_position] in self.full_sentence_delimiters:
            boundaries = self.preferred_quick_yield_boundaries
        else:
            boundaries = self.fallback_quick_yield_boundaries

        if not boundaries or boundaries[-1] != boundary_end:
            boundaries.append(boundary_end)

    def _fragment_lookahead_boundary(self):
        if self.fragment_lookahead_words <= 0:
            return None
        if len(self.buffer.split()) < self.fragment_lookahead_words:
            return None
        if self.preferred_quick_yield_boundaries:
            return self.preferred_quick_yield_boundaries[0]
        if self.fallback_quick_yield_boundaries:
            return self.fallback_quick_yield_boundaries[-1]
        return None

    def _shift_quick_yield_boundaries(self, consumed_length):
        self.preferred_quick_yield_boundaries = [
            position - consumed_length
            for position in self.preferred_quick_yield_boundaries
            if position >= consumed_length
        ]
        self.fallback_quick_yield_boundaries = [
            position - consumed_length
            for position in self.fallback_quick_yield_boundaries
            if position >= consumed_length
        ]

        if self.pending_quick_yield_boundary is not None:
            if self.pending_quick_yield_boundary >= consumed_length:
                self.pending_quick_yield_boundary -= consumed_length
            else:
                self.pending_quick_yield_boundary = None

    def _clear_quick_yield_boundaries(self):
        self.preferred_quick_yield_boundaries = []
        self.fallback_quick_yield_boundaries = []
        self.pending_quick_yield_boundary = None

    def _auto_context_boundary_offset(self):
        if not self.auto_context or self.last_delimiter_position < 0:
            return None

        boundary_position = self.last_delimiter_position
        boundary_end = self._quick_yield_boundary_end(boundary_position)
        if not self._has_quick_yield_lookahead(boundary_position):
            return None

        next_char = self.buffer[boundary_end + 1]
        action = self.quick_yield_boundary_detector.classify(
            self.buffer,
            boundary_position,
            next_char,
        )
        if action != SPLIT:
            return None

        return boundary_end + 1

    def _auto_context_matches_tokenizer(self, sentences, boundary_offset):
        offsets = _sentence_boundary_offsets(self.buffer, sentences)
        return bool(offsets) and offsets[0] == boundary_offset

    def _consume_quick_yield_text(self, boundary_position=None):
        original_buffer = self.buffer
        if boundary_position is None:
            text = original_buffer
            self.buffer = ""
            consumed_length = len(original_buffer)
        else:
            text = original_buffer[:boundary_position + 1]
            remainder = original_buffer[boundary_position + 1:]
            self.buffer = remainder.lstrip()
            consumed_length = len(original_buffer) - len(self.buffer)

        self._has_yielded = True
        self._consume_available_run_prefix(consumed_length)
        self._buffer_has_rule_terminator = any(
            mark in self.buffer for mark in _RULE_BASED_SENTENCE_TERMINATORS
        )
        self._shift_quick_yield_boundaries(consumed_length)
        if self.last_delimiter_position >= consumed_length:
            self.last_delimiter_position -= consumed_length
        else:
            self.last_delimiter_position = -1
        if self.fragment_lookahead_words > 0:
            self.word_count = sum(
                char.isspace() or char in self.sentence_fragment_delimiters
                for char in self.buffer
            )
        else:
            self.word_count = 0

        if self._available_run_id is not None:
            self._available_run_quick_yield = True

        if not self.quick_yield_every_fragment:
            # A fast fragment can itself finish a sentence. Keep the next
            # sentence eligible without treating every comma as a new sentence.
            terminal = text.rstrip(" \t\r").rstrip(_QUICK_YIELD_CLOSING_MARKS)
            end = len(terminal) - 1
            self.is_first_sentence = bool(
                self.quick_yield_for_all_sentences and terminal
                and terminal[-1] in self.full_sentence_delimiters
                and self.quick_yield_boundary_detector.classify(
                    original_buffer, end,
                    original_buffer[end + 1] if end + 1 < len(original_buffer) else None,
                    allow_terminal_end=True,
                ) == SPLIT
            )

        return _clean_text(text, self.cleanup_text_links, self.cleanup_text_emojis)

    def _filter_output_prefix(self, text):
        """Keep tokenization intact while preparing each emitted TTS chunk."""
        if not self.filter_first_non_alnum_characters:
            return text
        for index, char in enumerate(text):
            if char.isalnum():
                return text[index:]
        return ""

    def stream(self):
        """Yield queued text, preserving unprocessed input if processing fails."""
        try:
            for text in self._stream_chunks():
                text = self._filter_output_prefix(text)
                if text or not self.filter_first_non_alnum_characters:
                    yield text
        except Exception:
            queued = self._active_input_chunk
            if queued is not None:
                text = queued.text if isinstance(queued, AvailableTextRun) else queued
                remaining = text[self._active_input_remaining_start:]
                if remaining:
                    if isinstance(queued, AvailableTextRun):
                        remaining = AvailableTextRun(remaining, queued.run_id)
                    self.input_buffer.appendleft(remaining)
            self._available_run_chunk = None
            self._available_run_remaining_start = 0
            self._invalidate_available_run_lookahead()
            raise
        finally:
            self._active_input_chunk = None
            self._active_input_remaining_start = 0

    def _stream_chunks(self):
        while self.input_buffer:
            queued_chunk = self.input_buffer.popleft()
            self._active_input_chunk = queued_chunk
            self._active_input_remaining_start = 0
            if isinstance(queued_chunk, AvailableTextRun):
                chunk = queued_chunk.text
                if self._available_run_id != queued_chunk.run_id:
                    self._invalidate_available_run_lookahead()
                self._available_run_id = queued_chunk.run_id
                self._available_run_chunk = chunk
            else:
                chunk = queued_chunk
                self._available_run_id = None
                self._available_run_chunk = None
                self._available_run_quick_yield = False
                self._invalidate_available_run_lookahead()
            for char_index, char in enumerate(
                _generate_characters_from_chunk(chunk, self.log_characters)
            ):
                if self._available_run_id is not None:
                    self._available_run_chunk = chunk
                    self._available_run_remaining_start = char_index + 1
                if char:
                    extended_buffer = self.buffer + char
                    self.buffer = extended_buffer.lstrip()
                    self._active_input_remaining_start = char_index + 1
                    if len(extended_buffer) != len(self.buffer):
                        self._consume_available_run_prefix(
                            len(extended_buffer) - len(self.buffer)
                        )
                    if char in _RULE_BASED_SENTENCE_TERMINATORS:
                        self._buffer_has_rule_terminator = True

                    if (
                        self.is_first_sentence
                        and self.quick_yield_single_sentence_fragment
                        and self.pending_quick_yield_boundary is not None
                        and not self._available_run_allows_quick_yield()
                    ):
                        self.pending_quick_yield_boundary = None

                    if self.pending_quick_yield_boundary is not None:
                        boundary_position = self.pending_quick_yield_boundary
                        boundary_end = self._quick_yield_boundary_end(boundary_position)
                        if self._is_quick_yield_terminal(boundary_position):
                            if not self._has_quick_yield_lookahead(boundary_position):
                                continue
                            next_char = self.buffer[boundary_end + 1]
                        elif boundary_position < len(self.buffer) - 1:
                            next_char = self.buffer[boundary_position + 1]
                        else:
                            continue

                        if (
                            self._is_quick_yield_pre_terminal_closing_mark(boundary_position)
                            and next_char in _QUICK_YIELD_TERMINATORS
                        ):
                            self.pending_quick_yield_boundary = None
                        elif boundary_position < len(self.buffer) - 1:
                            action = self.quick_yield_boundary_detector.classify(
                                self.buffer,
                                boundary_position,
                                next_char,
                            )
                            if action != HOLD:
                                self.pending_quick_yield_boundary = None
                            if action == SPLIT and self._too_short_for_later_fragment(
                                boundary_position
                            ):
                                action = REJECT
                            if action == SPLIT and not self._has_speakable_text(boundary_end):
                                action = REJECT
                            if action == SPLIT:
                                if self.fragment_lookahead_words > 0:
                                    self._remember_quick_yield_boundary(
                                        boundary_position,
                                        boundary_end,
                                    )
                                else:
                                    yield_text = self._consume_quick_yield_text(boundary_end)
                                    if self.debug:
                                        print("\033[36mDebug: Yielding first sentence fragment: \"{}\" after confirming pending delimiter\033[0m".format(yield_text))
                                    yield yield_text
                                    continue

                    # Update word count on encountering space or sentence fragment delimiter
                    if char.isspace() or char in self.sentence_fragment_delimiters:
                        self.word_count += 1

                    if self.debug:
                        print("\033[36mDebug: Added char, buffer size: \"{}\"\033[0m".format(len(self.buffer)))

                    # Check conditions to yield first sentence fragment quickly
                    available_run_allows = True
                    if (
                        self.is_first_sentence
                        and self.quick_yield_single_sentence_fragment
                        and self._available_run_id is not None
                        and self._available_run_quick_yield
                        and (
                            self.pending_quick_yield_boundary is not None
                            or (self.buffer and self.buffer[-1] in self.sentence_fragment_delimiters)
                            or (
                                self.fragment_lookahead_words > 0
                                and (
                                    char.isspace()
                                    or char in self.sentence_fragment_delimiters
                                )
                            )
                            or (
                                char.isspace()
                                and self.word_count
                                >= self.force_first_fragment_after_words
                            )
                        )
                    ):
                        available_run_allows = self._available_run_allows_quick_yield()

                    if (
                        self.is_first_sentence
                        and len(self.buffer) > self.minimum_first_fragment_length
                        and self.quick_yield_single_sentence_fragment
                        and available_run_allows
                    ):

                        if self.buffer[-1] in self.sentence_fragment_delimiters:
                            boundary_position = len(self.buffer) - 1
                            if self._too_short_for_later_fragment(boundary_position):
                                continue
                            action = self.quick_yield_boundary_detector.classify(
                                self.buffer,
                                boundary_position,
                            )
                            if action == HOLD:
                                self.pending_quick_yield_boundary = boundary_position
                                continue
                            if action == REJECT:
                                continue
                            if self._is_quick_yield_terminal(boundary_position):
                                self.pending_quick_yield_boundary = boundary_position
                                continue
                            if self._is_quick_yield_pre_terminal_closing_mark(boundary_position):
                                self.pending_quick_yield_boundary = boundary_position
                                continue
                            if not self._has_speakable_text():
                                continue

                            if self.fragment_lookahead_words > 0:
                                self._remember_quick_yield_boundary(
                                    boundary_position,
                                )
                            else:
                                yield_text = self._consume_quick_yield_text()
                                if self.debug:
                                    print("\033[36mDebug: Yielding first sentence fragment: \"{}\" because buffer[-1] is sentence frag \033[0m".format(yield_text))

                                yield yield_text

                                continue

                        lookahead_boundary = None
                        if (
                            char.isspace()
                            or char in self.sentence_fragment_delimiters
                        ):
                            lookahead_boundary = self._fragment_lookahead_boundary()
                        if lookahead_boundary is not None:
                            yield_text = self._consume_quick_yield_text(
                                lookahead_boundary,
                            )
                            if self.debug:
                                print("\033[36mDebug: Yielding first sentence fragment: \"{}\" after fragment lookahead\033[0m".format(yield_text))
                            yield yield_text
                            continue

                        force_word_count = self.word_count
                        if self.fragment_lookahead_words > 0:
                            force_word_count = len(self.buffer.split())

                        if (
                            char.isspace()
                            and force_word_count >= self.force_first_fragment_after_words
                            and not (
                                self.minimum_later_fragment_length > 0
                                and self._has_yielded
                                and len(self.buffer) <= self.minimum_later_fragment_length
                            )
                        ):
                            word_count = force_word_count
                            yield_text = self._consume_quick_yield_text()
                            if self.debug:
                                print("\033[36mDebug: Yielding first sentence fragment: \"{}\" because word_count {} is >= force_first_fragment_after_words \033[0m".format(yield_text, word_count))

                            yield yield_text

                            continue

                    # Remember early delimiters while waiting for enough context.
                    if char in self.full_sentence_delimiters:
                        self.last_delimiter_position = len(self.buffer) - 1

                    context_ready = (
                        len(self.buffer) > self.minimum_sentence_length + self.context_size
                    )

                    # Continue accumulating characters if buffer is under minimum sentence length
                    if not context_ready:
                        if (
                            not self.auto_context
                            or self.last_delimiter_position < 0
                            or len(self.buffer) <= self.minimum_sentence_length
                        ):
                            continue

                    auto_context_boundary_offset = self._auto_context_boundary_offset()
                    if not context_ready and auto_context_boundary_offset is None:
                        continue

                    # Define context window for checking potential sentence boundaries
                    context_window_end_pos = len(self.buffer) - self.context_size - 1
                    context_window_start_pos = (
                        context_window_end_pos - self.context_size_look_overhead
                    )
                    if context_window_start_pos < 0:
                        context_window_start_pos = 0

                    # The built-in rule tokenizer cannot split without one of
                    # its terminators. Other tokenizers/callables keep their
                    # original invocation contract. Quick yield ran above.
                    if (self.tokenizer == "rule-based"
                            and self.tokenize_sentences is None
                            and not self._buffer_has_rule_terminator):
                        continue

                    # Tokenize sentences from buffer
                    sentences = _tokenize_sentences(
                        self.buffer,
                        self.tokenize_sentences,
                        self.tokenizer,
                        self.language,
                        self.never_split_numbers,
                    )

                    if self.debug:
                        print("\033[36mbuffer: \"{}\"\033[0m".format(self.buffer))
                        print("\033[36mlast_delimiter_position: {}\033[0m".format(self.last_delimiter_position))
                        print("\033[36mlen(sentences) > 2: {}\033[0m".format(len(sentences) > 2))
                        print("\033[36mcontext_window_start_pos: {}\033[0m".format(context_window_start_pos))
                        print("\033[36mcontext_window_end_pos: {}\033[0m".format(context_window_end_pos))

                    # Combine sentences below minimum_sentence_length with the next sentence(s)
                    combined_sentences = []
                    temp_sentence = ""

                    separators = _sentence_separators(self.buffer, sentences)
                    for sentence, separator in zip(sentences, separators):
                        if len(sentence) < self.minimum_sentence_length:
                            temp_sentence += (separator if temp_sentence else "") + sentence
                        else:
                            if temp_sentence:
                                temp_sentence += separator + sentence
                                combined_sentences.append(temp_sentence.strip())
                                temp_sentence = ""
                            else:
                                combined_sentences.append(sentence.strip())

                    # If there's a leftover temp_sentence that hasn't been appended
                    if temp_sentence:
                        combined_sentences.append(temp_sentence.strip())

                    # Replace the original sentences with the combined_sentences
                    sentences = combined_sentences

                    # Process and yield sentences based on conditions
                    auto_context_ready = (
                        auto_context_boundary_offset is not None
                        and self._auto_context_matches_tokenizer(
                            sentences,
                            auto_context_boundary_offset,
                        )
                    )
                    if auto_context_ready or (
                        context_ready
                        and (
                            len(sentences) > 2
                            or (
                                self.last_delimiter_position >= 0
                                and context_window_start_pos
                                <= self.last_delimiter_position
                                <= context_window_end_pos
                            )
                        )
                    ):

                        if len(sentences) > 1:
                            total_length_except_last = sum(
                                len(sentence) for sentence in sentences[:-1]
                            )
                            if total_length_except_last >= self.minimum_sentence_length:
                                for sentence in sentences[:-1]:
                                    yield_text = _clean_text(
                                        sentence,
                                        self.cleanup_text_links,
                                        self.cleanup_text_emojis)
                                    if self.debug:
                                        print("\033[36mDebug: Yielding sentence: \"{}\"\033[0m".format(yield_text))

                                    yield yield_text
                                    self.word_count = 0
                                    self._has_yielded = True

                                if self.quick_yield_for_all_sentences:
                                    self.is_first_sentence = True

                                # we need to remember if the buffer ends with space
                                # - sentences returned by the tokenizers are rtrimmed
                                # - this takes any blank spaces away from the last unfinshed sentence
                                # - we have to work around this by re-adding the blank space in this case
                                ends_with_space = self.buffer.endswith(" ")

                                # set buffer to last unfinshed sentence returned by tokenizers
                                remaining_sentence = sentences[-1]
                                remaining_start = self.buffer.rfind(remaining_sentence)
                                previous_buffer = self.buffer
                                self.buffer = remaining_sentence
                                self._buffer_has_rule_terminator = any(
                                    mark in self.buffer
                                    for mark in _RULE_BASED_SENTENCE_TERMINATORS
                                )

                                # reset the blank space if it was there:
                                if ends_with_space:
                                    self.buffer += " "

                                if (remaining_start >= 0
                                        and self.buffer == previous_buffer[remaining_start:]):
                                    self._consume_available_run_prefix(remaining_start)
                                    self._shift_quick_yield_boundaries(remaining_start)
                                else:
                                    # Whitespace normalization or custom token
                                    # rewriting invalidates every cached offset.
                                    self._invalidate_available_run_lookahead()
                                    self._clear_quick_yield_boundaries()

                                if self.fragment_lookahead_words > 0:
                                    self.word_count = sum(
                                        char.isspace()
                                        or char in self.sentence_fragment_delimiters
                                        for char in self.buffer
                                    )

                                # reset the last delimiter position after yielding
                                self.last_delimiter_position = -1

            # A bounded available run can finish at the whitespace before a
            # still-streaming control tag. Release an already complete sentence
            # without waiting for the next spoken word or flushing the stream.
            if (isinstance(queued_chunk, AvailableTextRun)
                    and self.quick_yield_single_sentence_fragment
                    and (self.is_first_sentence or self.quick_yield_for_all_sentences)
                    and self.fragment_lookahead_words == 0
                    and self.buffer and self.buffer[-1].isspace()):
                completed = self.buffer.rstrip()
                terminal = completed.rstrip(_QUICK_YIELD_CLOSING_MARKS)
                minimum = (self.minimum_first_fragment_length if self.is_first_sentence
                           else self.minimum_sentence_length)
                if (len(completed) > minimum and terminal
                        and terminal[-1] in self.full_sentence_delimiters
                        and self.quick_yield_boundary_detector.classify(
                            self.buffer, len(terminal) - 1,
                            self.buffer[len(terminal)],
                            allow_terminal_end=True,
                        ) == SPLIT):
                    yield self._consume_quick_yield_text(len(completed) - 1)

            self._available_run_chunk = None
            self._available_run_remaining_start = 0
            self._active_input_chunk = None
            self._active_input_remaining_start = 0

    def flush(self):
        """Drain queued input, yield the final tail, and reset for a new stream.

        Exhaust this iterator before adding new input. Repeated flushes without
        new input yield nothing. Tokenization errors leave the tail available
        for a retry.
        """
        yield from self.stream()
        sentences = _tokenize_sentences(
            self.buffer,
            self.tokenize_sentences,
            self.tokenizer,
            self.language,
            self.never_split_numbers,
        ) if self.buffer else []
        separators = _sentence_separators(self.buffer, sentences)
        self._reset_stream_state()
        sentence_buffer = ""

        for sentence, separator in zip(sentences, separators):
            sentence_buffer += (separator if sentence_buffer else "") + sentence
            if len(sentence_buffer) < self.minimum_sentence_length:
                continue

            yield_text = self._filter_output_prefix(_clean_text(
                sentence_buffer, self.cleanup_text_links, self.cleanup_text_emojis,
            ))
            if self.debug:
                print(f"Debug: Yielding final sentence(s): {yield_text!r}")
            if yield_text or not self.filter_first_non_alnum_characters:
                yield yield_text
            sentence_buffer = ""

        if sentence_buffer:
            yield_text = self._filter_output_prefix(_clean_text(
                sentence_buffer, self.cleanup_text_links, self.cleanup_text_emojis,
            ))
            if self.debug:
                print(f"Debug: Yielding remaining text: {yield_text!r}")
            if yield_text or not self.filter_first_non_alnum_characters:
                yield yield_text
