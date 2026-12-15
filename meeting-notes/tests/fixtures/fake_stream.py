#!/usr/bin/python3
"""Stand-in for `whisperkit-cli transcribe --stream`: prints the sample stream, then waits."""
import sys
import time
from pathlib import Path

sample = Path(__file__).with_name("stream_sample.txt").read_text(encoding="utf-8")
for line in sample.splitlines(keepends=True):
    sys.stdout.write(line)
    sys.stdout.flush()
    time.sleep(0.02)
time.sleep(60)
