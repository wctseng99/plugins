---
description: Export the recording as one audio file and a tidy transcript
argument-hint: '[--to <folder>] [--summary]'
allowed-tools: Bash
---

Follow references/exporting.md of the seatmate skill: check that the recording is stopped and transcribed, make sure an export folder is set, and agree the term corrections with the user. Then run:

```bash
"${CLAUDE_PLUGIN_ROOT}/bin/seatmate" export $ARGUMENTS
```

Add `--fixes` and send the agreed corrections on standard input when there are any. Then tell the user where the folder is and what is in it.
