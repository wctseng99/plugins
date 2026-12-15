# First use and troubleshooting

## Check the setup

Run `seatmate doctor`, tell the user each result briefly, then handle what failed:

- **Missing tools** (ffmpeg, whisperkit-cli, opencc): name them, and run `brew install <name>` only after the user agrees.
- **No Homebrew**: give the user the install command that doctor printed and ask them to run it in a terminal themselves (it asks for their password). Do not install it for them.
- **No speech model**: say that it is a download of about 1.5 GB, and run `seatmate doctor --download-model` only after the user agrees (it takes a few minutes; run it in the background).
- **The recorder cannot be prepared**: ask the user to run `xcode-select --install`.

## Microphone

- With the user's consent, run `seatmate doctor --mic-test` to record 3 seconds as a test.
- If the level is very low, the recording is completely silent, or starting a recording reports `no audio is arriving`, the usual cause is that microphone access is off. Ask the user to open System Settings → Privacy & Security → Microphone and allow the app they are using (Terminal, iTerm, Claude and VS Code each need it once).
- If the input device is an iPhone, ask the user to switch it in Control Center or System Settings → Sound → Input.

## Terminal command

Ask whether the user wants to type `seatmate` in any terminal (for example `seatmate stop`). Run `seatmate doctor --install-link` only if they agree.
