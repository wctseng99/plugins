# Seatmate

Seatmate sits in on a meeting, seminar, lecture or talk with you, like the person in the next seat. While the speaker is still talking, you can ask Claude about what is being said: "what is the speaker saying now?", "what were the key points just now?", "help me write a question for the speaker", "summarize so far".

To make that possible, it records the room on your Mac, shows live captions, and keeps a transcript up to date.

![A Claude Code window split in two: the conversation on the left, live captions in the terminal pane on the right](assets/demo.png)

*Illustration with made-up content.*

Everything runs on your Mac. Audio is transcribed with Whisper large-v3 turbo through [WhisperKit](https://github.com/argmaxinc/WhisperKit) and nothing is uploaded unless you [export](#export) a recording to a synced folder. English stays English, Chinese stays Chinese (converted to Traditional Chinese with Taiwan wording), and English terms inside Chinese speech are kept.

Requires an Apple-silicon Mac.

## Install

In Claude Code:

```
/plugin marketplace add wctseng99/plugins
/plugin install seatmate@plugins
```

See the [marketplace README](../README.md#install) for updates and auto-update.

## Get started

1. **Set up once, before your first event.** In Claude Code, run **`/seatmate:setup`** (or say "set up seatmate", 「設定 seatmate」). Claude lists what your Mac still needs, you say yes once, and it installs everything, tests the microphone and asks where recordings should be saved. It usually takes 5 to 15 minutes, most of it downloading, so do it ahead of time, not when the talk is about to start.
2. At the event, say **"start recording"** (or 「開始錄音」). Claude reminds you to get the speaker's consent, asks for a name and opens live captions. Captions appear after about 30 seconds, and the transcript gets its first lines after about two minutes.
3. Ask whenever you like: "what are they saying?", "key points so far", "help me write a question". Say **"stop recording"** when it's over, then **"summarize"**.

The setup installs `ffmpeg`, `whisperkit-cli` and `opencc` with [Homebrew](https://brew.sh) and downloads a speech model of about 1.5 GB (reused from MacWhisper if you already have it there) and a small model that tells speakers apart. It needs Homebrew and the Xcode Command Line Tools; when one of them is missing, it says how to install it. If you start recording without having set up, Claude offers the setup first.

## Usage

| Say | Slash command | What happens |
|:----|:--------------|:-------------|
| set up seatmate | `/seatmate:setup` | Says what your Mac still needs, installs it after one yes, tests the microphone |
| start recording | `/seatmate:start <name>` | Consent reminder, start recording, open live captions |
| pause / resume | `/seatmate:pause`, `/seatmate:resume` | Pause; finished segments keep transcribing. Resume continues in the same folder |
| stop recording | `/seatmate:stop` | Stop and wait for the transcript to finish |
| how is the recording going? | `/seatmate:status` | State, time recorded, transcription progress |
| open captions | `/seatmate:captions` | Reopen live captions |
| summarize | `/seatmate:summary` | Write `summary.md` |
| who said that? label the speakers | `/seatmate:speakers` | Tell the voices apart and put them on the transcript; you say who is who |
| export the recording | `/seatmate:export` | One audio file and a tidy transcript in your export folder |
| what is the speaker saying? key points? a question for the speaker? | | Claude reads the transcript and answers |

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

- **Recorder**: records the system default input in 2-minute segments. It is compiled on your Mac on first use.
- **Background transcriber**: transcribes each finished segment into `transcript.md`.
- **Live captions**: a separate streaming transcriber shown in a terminal; confirmed sentences go to `live.md`.
- **Speakers** (when you ask): the finished segments are joined, the voices in them are told apart, and the speakers are put on the transcript when it is read or exported.
- **Hook**: when you open a new Claude Code session, Claude is told if a recording is running, was paused or interrupted, or still has segments to transcribe. If you installed the `seatmate` terminal command, it is also moved to the plugin's current version after an update.

## Languages

- **Auto** (default): Whisper detects the language of each part.
- **English only / Chinese only**: the most reliable choice when you know the whole session is in one language. Say "use English", or switch mid-session with `seatmate lang en`.

In auto mode the first ten or so seconds after a language switch (for example, an English talk followed by Chinese Q&A) can be lost. Never lock an English talk to Chinese: it gets translated.

## Speakers

Say **"label the speakers"**, or ask **"who said that?"**, and the transcript reads as a conversation:

```
## 10:44:25

Speaker A: Shall we start with the budget?
Speaker B: Yes. I have the numbers here.
```

- **Voices, not people.** The speakers are told apart on your Mac and get letters. Tell Claude who is who ("A is Ann") and the letters become names, in the export as well. Seatmate keeps no voice profiles: names stay with that one recording, and the next one starts with letters again.
- **It can be wrong.** Short replies and people talking over each other are the hardest, and a quiet speaker may be merged with another. The transcript says so at the top, and `transcript.md` itself is never changed: `seatmate speakers --remove` takes the speakers off again.
- **During an event** the speakers cover what is transcribed so far and are provisional: as more is recorded, some lines move to another speaker. Label them once more after you stop; that run has heard everything.
- The speaker model (about 11 MB) comes with the setup. If you set up before 0.7.0, it is downloaded the first time, after you agree. A recording made before 0.6.0 has to be transcribed again first (`seatmate speakers --retime`).
- `seatmate speakers --count 3` says how many people speak, when you know.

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
- To keep or share a recording as one audio file and a tidy transcript, see [Export](#export).
- `~/Seatmate` is outside Desktop and Documents, which iCloud may sync. If the folder you choose is synced to iCloud, Dropbox and so on, or is inside a git repository, you are warned when you choose it.
- Settings (`config.json`) and the recorder live in `~/Library/Application Support/seatmate/`.

## Export

When a recording is finished, say **"export the recording"** to save it as a small folder for keeping or sharing, for example in your team's meeting folder on a shared drive:

```
2026-01-15_weekly-seminar/
  2026-01-15_weekly-seminar.m4a   all segments in one file, volume evened out (about 15 MB per hour)
  transcript.txt                  the transcript, arranged for reading
```

- **The transcript** gets a header that says what the file is, each section starts with its position in the audio file, and sentences that the two-minute segments cut in half are joined again.
- **Misheard names and terms**: Claude lists them and you confirm before anything is replaced. Only those terms change, never the sentences, and the file lists what was corrected. `transcript.md` in the recording's own folder keeps the original words.
- **Where it goes**: `seatmate export-folder <path>` chooses the export folder. `{year}` in the path stands for the year of each event, for example `…/Meetings/{year}`. Exporting again updates the same folder; a folder of the same name that holds another recording is never overwritten.
- **The summary** is included only when you ask for it.

Settings in `config.json`:

| Setting | Default | What it does |
|:--------|:--------|:-------------|
| `export_transcript_name` | `transcript.txt` | File name of the exported transcript |
| `export_summary_name` | `summary.md` | File name of the summary, when it is included |
| `export_extra_folders` | `[]` | Empty folders to create in each export, for example `["photos"]` |
| `export_audio_kbps` | `32` | Bitrate of the audio file; 48 is the most a 16 kHz recording uses |

## Privacy and safety

- Get the speaker's consent before recording.
- Audio stays on your Mac unless you export a recording to a cloud-synced folder; nothing is exported unless you ask. When you ask Claude a question, the transcript text it reads is sent to Claude, like any other conversation.
- Speakers are told apart on your Mac. No voice profile is kept, and a speaker has a name only when you give one.
- Closing Claude Code does **not** stop a recording, so a talk is never cut off halfway. The orange microphone indicator stays in the macOS menu bar while recording, and recording stops by itself, with a notification, after 20 minutes of silence or 4 hours. To stop it yourself, say "stop recording" in any session or run `seatmate stop` in a terminal.
- Your Mac won't idle-sleep while recording, but closing the lid still puts it to sleep and stops the recording.

## Troubleshooting

- **No sound recorded**: allow the app you're using (Terminal, iTerm, Claude, VS Code; each needs it once) in System Settings → Privacy & Security → Microphone.
- **It's using your iPhone's microphone**: Seatmate uses the system default input. Switch it in Control Center or System Settings → Sound → Input.
- **Slow on an 8 GB Mac**: transcription and live captions run two large models at once. Close the live captions when you don't need them, or point `model_path` and `tokenizer_path` in `config.json` to a smaller WhisperKit model.
- **A dialog offers to install the command line developer tools**: click Install and wait until it has finished; Seatmate needs them. Then run `/seatmate:setup` again.
- **Anything else**: ask Claude to "check seatmate"; it runs `seatmate doctor` and explains what it finds.

## Uninstall

1. `/plugin uninstall seatmate@plugins`
2. If you created the terminal command: `rm "$(brew --prefix)/bin/seatmate"`
3. Remove settings, the recorder and any downloaded model: `rm -rf ~/Library/Application\ Support/seatmate`

Recording folders (audio, transcripts, summaries; in `~/Seatmate` unless you chose another folder) are left alone; delete them yourself if you want.

## License

[MIT](LICENSE)
