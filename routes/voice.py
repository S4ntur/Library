"""
Voice: turn a spoken phrase into text with Whisper (an open-source speech recognition model).

The browser records a short phrase, converts it to a 16 kHz mono WAV file, and uploads it here.
Nothing is saved: the audio only exists in memory while it is turned into text, and the recognised
words are never written to the log (they may be a password).
The model runs on THIS computer through the `faster-whisper` library. It is downloaded the first
time it is used.
"""
import io
import logging
import os
import threading
import time
import wave

from flask import Blueprint, jsonify, request

from security import client_ip, count_hit, csrf_valid

logger = logging.getLogger(__name__)
bp = Blueprint("voice", __name__)

MAX_AUDIO_BYTES = 1_100_000          # a little over 30 seconds of 16 kHz audio
MAX_AUDIO_SECONDS = 30
MIN_AUDIO_SECONDS = 0.2
TRANSCRIBE_LANGUAGES = {"en", "ru"}  # add more Whisper language codes to allow them
TRANSCRIBE_PER_MINUTE = 20           # per IP address
TRANSCRIBE_WAIT_SECONDS = 30         # how long a request waits if Whisper is busy

_whisper_model = None
_whisper_load_lock = threading.Lock()
_whisper_busy = threading.Semaphore(1)       # one transcription at a time


def get_whisper_model():
    """Load the model the first time it is needed (it is downloaded once, then cached)."""
    global _whisper_model
    with _whisper_load_lock:
        if _whisper_model is None:
            from faster_whisper import WhisperModel   # only needed when voice is used

            name = os.environ.get("WHISPER_MODEL", "base")
            started = time.perf_counter()
            _whisper_model = WhisperModel(
                name,
                device=os.environ.get("WHISPER_DEVICE", "auto"),
                compute_type=os.environ.get("WHISPER_COMPUTE_TYPE", "int8"),
            )
            logger.info("Loaded Whisper model '%s' in %.1fs", name, time.perf_counter() - started)
        return _whisper_model


def wav_to_samples(data):
    """Read the uploaded WAV (must be 16 kHz, mono, 16-bit) into floats between -1 and 1."""
    import numpy as np

    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getframerate() != 16000:
                raise ValueError("The recording has the wrong format.")
            frames = wav.getnframes()
            if frames > 16000 * MAX_AUDIO_SECONDS:
                raise ValueError(f"The recording is longer than {MAX_AUDIO_SECONDS} seconds.")
            if frames < 16000 * MIN_AUDIO_SECONDS:
                raise ValueError("The recording is too short.")
            raw = wav.readframes(frames)
    except (wave.Error, EOFError):
        raise ValueError("The recording could not be read.")
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


@bp.route("/transcribe", methods=["POST"])
def transcribe():
    if not csrf_valid():
        return jsonify(error="This page expired. Reload it and try again."), 400
    if count_hit("transcribe", client_ip(), 60) > TRANSCRIBE_PER_MINUTE:
        return jsonify(error="Too many voice attempts. Wait a minute and try again."), 429

    upload = request.files.get("audio")
    language = request.form.get("lang", "en")
    if upload is None or language not in TRANSCRIBE_LANGUAGES:
        return jsonify(error="The voice request was not valid."), 400
    data = upload.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        return jsonify(error="The recording is too long."), 413
    try:
        samples = wav_to_samples(data)
    except ValueError as err:
        return jsonify(error=str(err)), 400

    if not _whisper_busy.acquire(timeout=TRANSCRIBE_WAIT_SECONDS):
        return jsonify(error="The speech recognizer is busy. Try again in a moment."), 503
    try:
        model = get_whisper_model()
        segments, _info = model.transcribe(
            samples,
            language=language,
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
    except ImportError:
        return jsonify(error="faster-whisper is not installed. Run: pip install -r requirements.txt"), 500
    except Exception:
        logger.exception("Whisper failed")      # the message never contains the audio or text
        return jsonify(error="Speech recognition failed on the server."), 500
    finally:
        _whisper_busy.release()

    return jsonify(text=text)
