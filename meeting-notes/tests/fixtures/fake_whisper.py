#!/usr/bin/python3
"""Stand-in for whisperkit-cli in tests: echoes the language and the audio file name."""
import os
import sys

args = sys.argv[1:]


def value(flag, default):
    return args[args.index(flag) + 1] if flag in args else default


audio = value("--audio-path", "")
fail = os.environ.get("MEETING_NOTES_FAKE_FAIL")
if fail and fail in audio:
    sys.stderr.write("boom\n")
    sys.exit(1)
print(f"FAKE lang={value('--language', 'auto')} file={os.path.basename(audio)}")
