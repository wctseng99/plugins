---
description: Start recording and open live captions
argument-hint: '[event name] [--lang auto|en|zh]'
allowed-tools: Bash
---

First do steps 1 and 2 of "Start recording" in the seatmate skill (remind the user to get the speakers' consent; ask for the event name or language only if $ARGUMENTS does not give it). Then run:

```bash
"${CLAUDE_PLUGIN_ROOT}/bin/seatmate" start $ARGUMENTS
```

Quote the event name if it contains spaces. Then handle the exit code, open captions and reply to the user as the seatmate skill says.
