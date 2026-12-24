"""Recognise the spoken language of audio tracks, in a process of its own.

Started by ``audio_tags.py`` as a script, so the speech model leaves the memory
of the web server again and runs at low priority. Needs the optional package
faster-whisper; everything happens on this machine, only the model itself
(about 75 MB) is fetched once.

Reads one JSON list ``[path, track, seconds]`` per line and answers each with
``[language, complete]``: the language is None when it is not certain, and
``complete`` is false when the file could not be read properly this time.
"""

import json
import os
import subprocess
import sys

MODEL = "tiny"
RATE = 16000
WINDOW = 30  # seconds the model listens to at a time
SPOTS = (0.3, 0.5, 0.7)  # past the opening, before the credits
SURE = 0.6
PLAIN = 0.9  # two spots this clear need no third
CODES = {
    "de": "deu",
    "en": "eng",
    "ja": "jpn",
    "fr": "fra",
    "es": "spa",
    "it": "ita",
    "ko": "kor",
    "zh": "zho",
}


def decide(votes):
    """The language of ``[{code: probability}]``, or None when in doubt.

    Two spots have to agree, and the average has to be clear: a song or a quiet
    scene makes the model guess.
    """
    if len(votes) < 2:
        return None
    totals = {}
    for vote in votes:
        for code, share in vote.items():
            totals[code] = totals.get(code, 0.0) + share / len(votes)
    best = max(totals, key=totals.get)
    agreeing = sum(max(vote, key=vote.get) == best for vote in votes)
    if totals[best] < SURE or agreeing < 2:
        return None
    return CODES.get(best)


def _plain(votes):
    first, second = (max(vote, key=vote.get) for vote in votes)
    return first == second and min(vote[first] for vote in votes) >= PLAIN


def _samples(path, track, start):
    import numpy

    done = subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-nostdin", "-ss", str(int(start))),
            *("-i", path, "-t", str(WINDOW), "-map", f"0:a:{track}"),
            *("-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"),
        ],
        capture_output=True,
        timeout=90,
        check=False,
    )
    data = done.stdout[: len(done.stdout) // 2 * 2]
    if not data and done.returncode != 0:
        raise OSError("the file could not be read")
    return numpy.frombuffer(data, numpy.int16).astype(numpy.float32) / 32768


def listen(model, path, track, seconds):
    if seconds < WINDOW * 5:
        # Too short, or of unknown length: all spots would be the same one
        return None, True
    votes, complete = [], True
    for spot in SPOTS:
        if len(votes) == 2 and _plain(votes):
            break
        try:
            samples = _samples(path, track, seconds * spot)
        except (OSError, subprocess.SubprocessError):
            complete = False
            continue
        if len(samples) < RATE * 5:
            continue
        votes.append(dict(model.detect_language(samples)[2]))
    return decide(votes), complete


def main():
    if hasattr(os, "nice"):
        os.nice(10)
    from faster_whisper import WhisperModel

    model = WhisperModel(MODEL, device="cpu", compute_type="int8", cpu_threads=1)
    print(json.dumps("ready"), flush=True)
    for line in sys.stdin:
        path, track, seconds = json.loads(line)
        try:
            answer = listen(model, path, track, seconds)
        except Exception:  # one odd file must not end the run
            answer = None, False
        print(json.dumps(answer), flush=True)


if __name__ == "__main__":
    main()
