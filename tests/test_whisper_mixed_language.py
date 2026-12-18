"""Urdu/Hindi mixed with English, on the on-device Whisper models."""

import numpy as np

from freefall.audio import local_speech
from freefall.audio.local_speech import collapse_repeats, whisper_text


def test_a_decoding_loop_is_cut():
    assert collapse_repeats("अरे " + "आप " * 200) == "अरे आप आप"
    assert collapse_repeats("go to " * 50 + "home") == "go to go to home"
    assert collapse_repeats("Open Safari and search for the weather") == "Open Safari and search for the weather"
    assert collapse_repeats("no no that one") == "no no that one"


class FakeWhisper:
    """Answers like onnx-asr's Whisper: detects `lang`, then writes per task/language."""

    def __init__(self, lang, answers):
        names = ["<|startoftranscript|>", "<|endoftext|>", "<|transcribe|>", "<|translate|>", "<|notimestamps|>",
                 "<|en|>", "<|hi|>", "<|ur|>"]
        self._tokens = {n: i for i, n in enumerate(names)}
        self._vocab = {i: n for n, i in self._tokens.items()}
        self._detect_lang_input = np.array([[0]])
        self._transcribe_input = np.array([[0, 1, 2, 4]])
        self.lang, self.answers, self.caps = lang, answers, []

    def _encode(self, wave, lens):
        return "enc"

    def _decoding(self, enc, tokens, cap=448):
        self.caps.append(cap)
        if tokens.shape[1] == 1:
            return np.array([[0, self._tokens[f"<|{self.lang}|>"], 1]])
        return np.array([[self._vocab[int(tokens[0, 1])], self._vocab[int(tokens[0, 2])]]], dtype=object)

    def _decode_tokens(self, row):
        class R:
            text = self.answers[(row[0].strip("<|>"), row[1].strip("<|>"))]
        return R


def test_urdu_english_speech_reaches_the_planner_in_english_and_urdu():
    m = FakeWhisper("hi", {("ur", "transcribe"): "کروم کھولو", ("hi", "translate"): "Open Chrome."})
    assert whisper_text(m, np.zeros(16000, np.float32)) == "Open Chrome. (said in Urdu/Hindi: کروم کھولو)"
    assert max(m.caps) < 448  # a one-second request cannot run on for 448 tokens


def test_english_speech_is_transcribed_once():
    m = FakeWhisper("en", {("en", "transcribe"): "Open Safari."})
    assert whisper_text(m, np.zeros(16000, np.float32)) == "Open Safari."


def test_a_language_hint_skips_detection():
    m = FakeWhisper("hi", {("en", "transcribe"): "Open Safari."})
    assert whisper_text(m, np.zeros(16000, np.float32), "en-US") == "Open Safari."


def test_whisper_models_detect_the_language_themselves():
    assert local_speech.MODELS["whisper:small"].languages == ()
