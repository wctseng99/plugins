# Seatmate

Seatmate sits in on a meeting, seminar, lecture or talk with you, like the person in the next seat. While the speaker is still talking, you can ask Claude about what is being said: "what is the speaker saying now?", "what were the key points just now?", "help me write a question for the speaker", "summarize so far".

To make that possible, it records the room on your Mac, shows live captions, and keeps a transcript up to date.

![A Claude Code window split in two: the conversation on the left, live captions in the terminal pane on the right](assets/demo.png)

*Illustration with made-up content: one Claude Code window, with the conversation on the left and live captions in its terminal pane on the right.*

Everything runs on your Mac. Audio is captured with macOS's own audio engine, transcribed with Whisper large-v3 turbo through [WhisperKit](https://github.com/argmaxinc/WhisperKit), and never uploaded. English stays English, Chinese stays Chinese (converted to Traditional Chinese with Taiwan wording), and English terms inside Chinese speech are kept.

Requires an Apple-silicon Mac.

## Install

In Claude Code:

```
/plugin marketplace add wctseng99/plugins
/plugin install seatmate@plugins
```

See the [marketplace README](../README.md#install) for updates and auto-update.

Upgrading from `meeting-notes` (0.2.x)? Follow the 0.3.0 steps in the [changelog](CHANGELOG.md). Your settings move over automatically and your recordings stay where they are.

## Get started

1. **Set up before your first event.** In Claude Code, say **"check seatmate"** (or 「檢查 seatmate」). Claude checks your setup, installs what is missing after asking you, and asks where recordings should be saved. On a new Mac this takes a while, so do it ahead of time, not when the talk is about to start.
2. At the event, say **"start recording"** (or 「開始錄音」). Claude reminds you to get the speaker's consent, asks for a name and opens live captions.
3. Ask questions whenever you like. Say **"stop recording"** when it's over, then **"summarize"**.

The setup check looks for `ffmpeg`, `whisperkit-cli` and `opencc` (installed with Homebrew), builds the small recorder with the Xcode Command Line Tools, and finds the speech model. If you already use MacWhisper with the large-v3 turbo model, Seatmate reuses it; otherwise it downloads about 1.5 GB. Claude asks before installing or downloading anything.

Recordings are saved in the `Seatmate` folder in your home folder unless you choose another. You can change it later by asking Claude.

If you skip the setup and say "start recording" straight away, Claude runs the same check then.

## Usage

| Say | Slash command | What happens |
|:----|:--------------|:-------------|
| start recording | `/seatmate:start <name>` | Consent reminder, start recording, open live captions |
| pause / resume | `/seatmate:pause`, `/seatmate:resume` | Pause; finished segments keep transcribing. Resume continues in the same folder |
| stop recording | `/seatmate:stop` | Stop and wait for the transcript to finish |
| how is the recording going? | `/seatmate:status` | State, time recorded, transcription progress |
| open captions | `/seatmate:captions` | Reopen live captions |
| summarize | `/seatmate:summary` | Write `summary.md` |
| where are my recordings? | | Show the latest recording in Finder |
| save recordings in another folder | | Change the recordings folder for new recordings |
| what is the speaker saying? key points? a question for the speaker? | | Claude reads the transcript and answers |

```
what did the speaker say about the budget in the last ten minutes?
```

```
write two questions I could ask about their forecasting method, in English
```

Pressing Ctrl+C in the caption window only closes the captions; recording continues.

## How it works

```mermaid
flowchart LR
  M[Microphone] --> R[seatmate-rec<br/>AVAudioEngine]
  R -->|2-minute segments| A[audio/seg_*.wav]
  A --> T[Background transcriber<br/>whisperkit-cli]
  T --> TR[transcript.md]
  M --> S[Live captions<br/>whisperkit-cli --stream]
  S --> L[live.md]
  TR --> C[Claude answers and summarizes]
  L --> C
  H[SessionStart hook] -.->|recording running, paused or interrupted| C
```

- **Recorder** (`recorder/seatmate-rec.swift`): records the system default input to 16 kHz mono WAV segments. It is compiled on your Mac on first use. (ffmpeg's macOS audio input drops about 11% of the audio, which is why this exists.)
- **Background transcriber**: transcribes each finished segment into `transcript.md`, filters out sentences Whisper invents on silence, and stops the recording after 20 minutes of silence or 4 hours.
- **Live captions**: a separate streaming transcriber shown in a terminal; confirmed sentences go to `live.md`.
- **Skill** (`skills/seatmate`): tells Claude how to run the `seatmate` command, and how to answer from `live.md` and `transcript.md`.
- **Hook** (`hooks/hooks.json`): when you open a new Claude Code session, Claude is told in one line if a recording is running, was paused or interrupted in the last 12 hours, or still has segments to transcribe. Otherwise it prints nothing.

## Languages

- **Auto** (default): Whisper detects the language of each part.
- **English only / Chinese only**: the most reliable choice when you know the whole session is in one language. Say "use English", or switch mid-session with `seatmate lang en`.

In auto mode the first ten or so seconds after a language switch (for example, an English talk followed by Chinese Q&A) can be lost. Never lock an English talk to Chinese: it gets translated.

## Files

Each recording gets its own folder inside your recordings folder, which is `~/Seatmate` unless you chose another:

```
2026-01-15_weekly-seminar/
  audio/seg_20260115_104425.wav   2-minute segments (about 115 MB per hour)
  transcript.md                   transcript
  live.md                         live caption sentences
  summary.md                      summary (when you ask for one)
```

- `seatmate folder` shows the recordings folder, `seatmate folder <path>` changes it for new recordings, and `seatmate reveal` shows the latest recording in Finder. Or ask Claude.
- To keep one recording somewhere else, open Claude Code in that folder and say "record in this folder" (`seatmate start <name> --here`).
- `~/Seatmate` is outside Desktop and Documents, which iCloud may sync. If the folder you choose is synced to iCloud, Dropbox and so on, or is inside a git repository, you are warned when you choose it.
- Recordings made before 0.4.0 stay in the folders where they were made.

Settings and the recorder live in `~/Library/Application Support/seatmate/`.

## Privacy and safety

- Get the speaker's consent before recording.
- Audio stays on your Mac. When you ask Claude a question, the transcript text it reads is sent to Claude, like any other conversation.
- Closing Claude Code does **not** stop a recording, so a talk is never cut off halfway. So that it isn't forgotten:
  - the orange microphone indicator stays in the macOS menu bar while recording;
  - a notification appears when recording starts and when it stops by itself;
  - recording stops after 20 minutes of silence or 4 hours (`silence_minutes`, `max_hours` in `config.json`);
  - a new Claude Code session is told about it (see the hook above);
  - "stop recording" in any session, or `seatmate stop` in a terminal, stops it.
- Your Mac won't idle-sleep while recording, but closing the lid still puts it to sleep and stops the recording.

## Troubleshooting

- **No sound recorded**: allow the app you're using (Terminal, iTerm, Claude, VS Code; each needs it once) in System Settings → Privacy & Security → Microphone.
- **It's using your iPhone's microphone**: Seatmate uses the system default input. Switch it in Control Center or System Settings → Sound → Input.
- **Slow on an 8 GB Mac**: transcription and live captions run two large models at once. Use fewer captions, or point `model_path` and `tokenizer_path` in `config.json` to a smaller WhisperKit model.
- **Anything else**: ask Claude to "check seatmate"; it runs `seatmate doctor` and explains what it finds.

## Uninstall

1. `/plugin uninstall seatmate@plugins`
2. If you created the terminal command: `rm "$(brew --prefix)/bin/seatmate"`
3. Remove settings, the recorder and any downloaded model: `rm -rf ~/Library/Application\ Support/seatmate`

Recording folders (audio, transcripts, summaries; in `~/Seatmate` unless you chose another folder) are left alone; delete them yourself if you want.

## License

[MIT](LICENSE)
