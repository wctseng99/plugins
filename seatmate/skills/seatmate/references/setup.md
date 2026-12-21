# First use and troubleshooting

## Check the setup

Run `seatmate doctor`, tell the user each result briefly, then handle what failed:

- **Missing tools** (ffmpeg, whisperkit-cli, opencc): name them, and run `brew install <name>` only after the user agrees.
- **No Homebrew**: give the user the install command that doctor printed and ask them to run it in a terminal themselves (it asks for their password). Do not install it for them.
- **No speech model**: say that it is a download of about 1.5 GB, and run `seatmate doctor --download-model` only after the user agrees (it takes a few minutes; run it in the background).
- **The recorder cannot be prepared**: ask the user to run `xcode-select --install`.
- **Recordings folder not chosen yet**: follow "Where recordings are saved" below. A download or an install that is still running is a good moment to ask.

## Where recordings are saved

Every recording gets its own folder inside one recordings folder: by default the "Seatmate" folder in the user's home folder. `seatmate folder` shows it. When it says `Not chosen yet`, ask once:

> Where should recordings and transcripts be saved?
> - `/Users/<name>/Seatmate` (default): Stored on this Mac and outside iCloud sync.
> - Custom folder: Save to a folder you specify.

- Show the default as the full path that `seatmate folder` prints, not as `~/Seatmate` and not as a description of the folder.
- Ask it together with the event name and the language. When it would be the only question, do not hold the recording up: start recording first, then ask.
- **The default**, or the user has no preference: run `seatmate folder --default`.
- **Custom folder**: let the user pick one if you have a tool that shows a folder picker; otherwise ask for the path. Then run `seatmate folder "<path>"`, which creates the folder when it does not exist. If they cancel the picker, do not open it again and do not choose for them: ask whether they want to type a path or keep the default.
- **A folder from the picker**: a picker only offers folders that exist, so the user usually picks the place where the recordings folder should go, not the recordings folder itself. Unless the picked folder is empty (`ls -A` shows nothing but `.DS_Store`) or is already named `Seatmate`, ask before you run `seatmate folder`:

  > Save recordings in a new `Seatmate` folder there, or in the folder you picked?
  > - `<picked>/Seatmate` (recommended): A new folder, so recordings stay apart from what is already there.
  > - `<picked>`: Each recording's folder goes next to what is already there.

  Show both as full paths. A path the user typed is used as it is.
- Exit code 3: that folder is cloud-synced or inside a git repository. Relay the warning and ask whether to use it anyway (rerun with `--accept-location`) or to choose another.
- Afterwards confirm the full path of the recordings folder. Say that you can show the folder in Finder (`seatmate reveal`) and that they can change it at any time by asking you. A change applies to new recordings; earlier ones stay where they are.

## Microphone

- With the user's consent, run `seatmate doctor --mic-test` to record 3 seconds as a test.
- If the level is very low, the recording is completely silent, or starting a recording reports `no audio is arriving`, the usual cause is that microphone access is off. Ask the user to open System Settings → Privacy & Security → Microphone and allow the app they are using (Terminal, iTerm, Claude and VS Code each need it once).
- If the input device is an iPhone, ask the user to switch it in Control Center or System Settings → Sound → Input.

## Terminal command

Ask whether the user wants to type `seatmate` in any terminal (for example `seatmate stop`). Run `seatmate doctor --install-link` only if they agree. After a plugin update the command moves to the new version by itself when the next session starts; nothing needs to be run again.
