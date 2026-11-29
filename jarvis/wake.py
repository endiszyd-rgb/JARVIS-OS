"""Local wake word „Jarvis” for standby (owner decision: option A).

While JARVIS waits, microphone audio goes only to this computer: a voice activity detector (Silero VAD) cuts out
phrases and a small multilingual speech recogniser (Whisper base, int8, language pl) writes them as text. A phrase
that contains „Jarvis” (also as Polish ears and Whisper write it: „Dżarwis”, „Jarwis”, „Żarwis”, „Hej, Jarvis”…)
wakes the conversation, and that phrase's audio is handed to Gemini, so „Jarvis, otwórz bramę” works in one breath.
Nothing is sent to Google and nothing is paid in standby. Models ship in the installer (``tools\\wake``) or come
from ``JARVIS_WAKE_MODELS``; without them standby is unavailable and the panel says why.
"""
import array
import os
import re
import sys
import threading
import unicodedata
from pathlib import Path

SAMPLE_RATE = 16000
MODEL_FILES = {'vad': 'silero_vad.onnx', 'encoder': 'base-encoder.int8.onnx', 'decoder': 'base-decoder.int8.onnx',
               'tokens': 'base-tokens.txt'}
# How Whisper writes „Jarvis” said by a Polish speaker; matched with edit distance ≤ 1 per word.
VARIANTS = ('jarvis', 'jarwis', 'zarwis', 'dzarwis', 'dzarvis', 'jarwiz', 'jervis', 'dzarwiz', 'jalwis')
MAX_SEGMENT_SECONDS = 8
MAX_BACKLOG = 3


def fold(text):
    text = unicodedata.normalize('NFKD', str(text).replace('ł', 'l').replace('Ł', 'L'))
    return ''.join(ch for ch in text if not unicodedata.combining(ch)).lower()


def distance(a, b):
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def is_wake(text, extra=()):
    """True when the transcript contains the wake word. ``extra``: owner's own spellings from the settings."""
    words = re.findall(r'[a-z]+', fold(text))
    candidates = words + [a + b for a, b in zip(words, words[1:])]  # „ja arwis”, „hej arwis” written apart
    variants = VARIANTS + tuple(fold(e) for e in extra if e)
    for word in candidates:
        if word.startswith('jarv'):
            return True
        if 4 <= len(word) <= 10 and min(distance(word, v) for v in variants) <= 1:
            return True
    return False


def model_dir():
    """Set by the Windows launcher to <install>\\tools\\wake; developers point it at their own copy."""
    return Path(os.environ.get('JARVIS_WAKE_MODELS', '').strip() or '')


def status(directory=None):
    """{'available': bool, 'reason': str} — whether standby can run on this computer."""
    directory = Path(directory) if directory else model_dir()
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError:
        return {'available': False, 'reason': 'Brak biblioteki rozpoznawania mowy (sherpa-onnx) — zainstaluj JARVIS z aktualnego instalatora.'}
    if str(directory) in ('', '.') or not all((directory / name).is_file() for name in MODEL_FILES.values()):
        return {'available': False, 'reason': 'Brak modeli słowa „Jarvis” — są w instalatorze 0.22.0 lub nowszym (folder tools\\wake).'}
    return {'available': True, 'reason': ''}


def pcm16_to_floats(pcm):
    samples = array.array('h')
    samples.frombytes(pcm[:len(pcm) // 2 * 2])
    if sys.byteorder == 'big':
        samples.byteswap()
    return [s / 32768.0 for s in samples]


def floats_to_pcm16(samples):
    out = array.array('h', (max(-32768, min(32767, int(round(s * 32767)))) for s in samples))
    if sys.byteorder == 'big':
        out.byteswap()
    return out.tobytes()


class Engine:
    """Loaded once per process; transcription is serialized (one recogniser, a few hundred ms per phrase)."""

    def __init__(self, directory, threads=2):
        import sherpa_onnx
        self.sherpa = sherpa_onnx
        self.directory = Path(directory)
        files = {key: str(self.directory / name) for key, name in MODEL_FILES.items()}
        self.files = files
        self.recognizer = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=files['encoder'], decoder=files['decoder'], tokens=files['tokens'], language='pl', task='transcribe',
            num_threads=threads)
        self.lock = threading.Lock()

    def new_vad(self):
        config = self.sherpa.VadModelConfig()
        config.silero_vad.model = self.files['vad']
        config.silero_vad.threshold = 0.5
        config.silero_vad.min_silence_duration = 0.35
        config.silero_vad.min_speech_duration = 0.2
        config.silero_vad.max_speech_duration = MAX_SEGMENT_SECONDS
        config.silero_vad.window_size = 512
        config.sample_rate = SAMPLE_RATE
        config.num_threads = 1
        return self.sherpa.VoiceActivityDetector(config, buffer_size_in_seconds=30)

    def transcribe(self, samples):
        with self.lock:
            stream = self.recognizer.create_stream()
            stream.set_option('max_tokens_per_second', '15')  # Polish needs more than Whisper's default 6
            stream.accept_waveform(SAMPLE_RATE, samples)
            self.recognizer.decode_stream(stream)
            return stream.result.text.strip()


class Listener:
    """One microphone stream in standby: PCM16 in, finished phrases (float samples) out."""

    def __init__(self, engine):
        self.engine = engine
        self.vad = engine.new_vad()

    def feed(self, pcm16):
        self.vad.accept_waveform(pcm16_to_floats(pcm16))
        segments = []
        while not self.vad.empty():
            segments.append(list(self.vad.front.samples))
            self.vad.pop()
        return segments[-MAX_BACKLOG:]

    def transcribe(self, samples):
        return self.engine.transcribe(samples)

    def reset(self):
        self.vad.reset()


_engine = None
_engine_lock = threading.Lock()


def engine(directory=None):
    """Shared engine, created on first use (loading takes ~1 s and ~300 MB RAM)."""
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = Engine(directory or model_dir())
        return _engine
