---
description: Tell the speakers apart and name them on the transcript
argument-hint: '[--count <n>] [--name A=<name>]'
allowed-tools: Bash
---

Follow references/speakers.md of the seatmate skill. Run:

```bash
"${CLAUDE_PLUGIN_ROOT}/bin/seatmate" speakers $ARGUMENTS
```

Handle exit codes 4 and 5 as that reference says. Then show the user the speakers it found and ask who is who.
