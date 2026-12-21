#!/usr/bin/python3
"""Stand-in for whisperkit-cli in tests.

transcribe: echoes the language and the audio file name; with --report-path, also writes a report
of two phrases, one per half second. diarize: writes the turns in SEATMATE_FAKE_RTTM (or two
speakers taking half-second turns), and "downloads" the speaker model when asked to.
"""
import json
import os
import sys

args = sys.argv[1:]


def value(flag, default):
    return args[args.index(flag) + 1] if flag in args else default


audio = value("--audio-path", "")
fail = os.environ.get("SEATMATE_FAKE_FAIL")
if fail and fail in audio:
    sys.stderr.write("boom\n")
    sys.exit(1)

if args and args[0] == "diarize":
    download = value("--download-model-path", "")
    model = value("--model-path", "")
    if download:
        model = os.path.join(download, "models", "argmaxinc", "speakerkit-coreml")
        for part in ("speaker_segmenter", "speaker_embedder", "speaker_clusterer"):
            os.makedirs(os.path.join(model, part), exist_ok=True)
    if not os.path.isdir(os.path.join(model, "speaker_segmenter")):
        sys.stderr.write(f"Error: The model is not found at {model}\n")
        sys.exit(1)
    turns = os.environ.get("SEATMATE_FAKE_RTTM")
    if turns is None:
        turns = "".join(f"SPEAKER audio 1 {i * 0.5:.3f} 0.500 <NA> <NA> {'XY'[i % 2]} <NA> <NA>\n" for i in range(40))
    with open(value("--rttm-path", os.devnull), "w", encoding="utf-8") as f:
        f.write(turns)
    sys.exit(0)

words = [f"FAKE lang={value('--language', 'auto')}", f"file={os.path.basename(audio)}"]
report = value("--report-path", "")
if report and "--report" in args:
    stem = os.path.splitext(os.path.basename(audio))[0]
    segments = [{"start": i * 0.5, "end": (i + 1) * 0.5, "text": f"<|{i * 0.5:.2f}|>{word}<|{(i + 1) * 0.5:.2f}|>"}
                for i, word in enumerate(words)]
    with open(os.path.join(report, f"{stem}.json"), "w", encoding="utf-8") as f:
        json.dump({"text": " ".join(words), "segments": segments}, f)
print(" ".join(words))
