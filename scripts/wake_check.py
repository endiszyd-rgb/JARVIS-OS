"""CI check of the standby models on Windows: load sherpa-onnx + Silero VAD + Whisper base from the installer payload,
run a second of silence and a synthetic tone through the detector and print the timings.

Usage: <payload>\\runtime\\python.exe -I scripts\\wake_check.py <payload>\\tools\\wake <payload>\\app
"""
import json
import math
import sys
import time
from pathlib import Path

models, app = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(app))
from jarvis import wake  # noqa: E402

state = wake.status(models)
if not state['available']:
    raise SystemExit('wake models unavailable: ' + state['reason'])
started = time.monotonic()
engine = wake.Engine(models)
loaded = time.monotonic() - started
listener = wake.Listener(engine)
tone = wake.floats_to_pcm16([0.3 * math.sin(2 * math.pi * 220 * i / 16000) for i in range(16000)])
segments = []
for chunk in (b'\0\0' * 16000, tone, b'\0\0' * 16000):
    for offset in range(0, len(chunk), 3200):
        segments += listener.feed(chunk[offset:offset + 3200])
started = time.monotonic()
text = engine.transcribe([0.0] * 16000)
print(json.dumps({'loaded_seconds': round(loaded, 2), 'silence_transcript': text, 'decode_seconds': round(time.monotonic() - started, 2),
                  'segments_from_tone': len(segments), 'wake_on_silence': wake.is_wake(text)}))
if wake.is_wake(text):
    raise SystemExit('silence must never wake JARVIS')
