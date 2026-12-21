# Changelog

## 0.7.0 (2026-12-21)

- **One setup, one yes.** `/seatmate:setup` (or "set up seatmate", or `seatmate setup`) lists what a Mac still needs before its first recording and, after a single yes, does all of it: installs `ffmpeg`, `whisperkit-cli` and `opencc` with Homebrew, prepares the recorder, downloads the speech model and the speaker model, and records 3 seconds to test the microphone. Before, each tool and each download was a separate question. Run again after a problem, it continues from where it stopped.
- The microphone test is part of the setup, so macOS asks for microphone access then and not in the first minute of a real event. While that dialog is open the test goes on listening, for up to 30 seconds, so there is time to click Allow.
- A Mac that already has the tools and a speech model can record, and `seatmate setup` says so. Until its microphone has been tried there (the test has passed, or a recording was started), it also offers to finish the setup: the microphone test and whatever else was never done on that Mac.
- **Starting without having set up** no longer fails halfway through the questions. Claude checks first and offers the setup; `seatmate start` says in one line what is missing and exits with code 6.
- **The first recording says what to expect**: live captions after about 30 seconds, the first lines of the transcript after about two minutes, and a few things to ask Claude while it runs.
- `seatmate doctor` ends with `Ready to record.` or with how many things are left to fix, and `seatmate` without a command points a new user to `seatmate setup`.
- When Homebrew or the Command Line Tools are missing, the setup says how to install them; it does not install them itself, since that asks for your password.
- Homebrew's tools are found in `/opt/homebrew/bin` even when that folder is not on `PATH`, as in a Claude Code session that was already open while Homebrew was being installed. Before, they were reported missing until the session was restarted.

## 0.6.1 (2026-12-21)

- **The `seatmate` terminal command follows plugin updates.** The plugin is installed in a folder named after its version, so a command installed with `seatmate doctor --install-link` went on running the version that created it: after an update, `seatmate stop` in a terminal could be several versions behind the plugin Claude was using. Now, when a new Claude Code session starts, a command that still points at an older version of the installed plugin is moved to the current one.
- Only that case is changed. No command is created for someone who never installed one, and a command that belongs to something else, points at another copy of seatmate (a development checkout) or already runs a newer version is left as it is.

## 0.6.0 (2026-12-21)

- **Who said what.** Say "label the speakers" or ask "who said that?", or use `/seatmate:speakers` or `seatmate speakers`. The voices in the recording are told apart on your Mac, and the transcript reads as a conversation: each line starts with `Speaker A`, `Speaker B` and so on.
- **Names come from you.** Claude shows each speaker with how long they spoke and two things they said; tell it who is who and the letters become names (`seatmate speakers --name A=Ann`). Two letters with the same name read as one speaker. Seatmate keeps no voice profiles: names stay with that one recording.
- `transcript.md` is never changed. The speakers are put on when the transcript is read (`seatmate transcript`; `--plain` leaves them out) and when it is exported, and `seatmate speakers --remove` takes them off again. Both say at the top that a line may be under the wrong speaker.
- It also works during an event, on what is transcribed so far. Those labels are provisional: as more is recorded, some lines move to another speaker, while letters and names stay with the same person. Label once more after you stop.
- The export joins a sentence that a two-minute segment cut in half only when the same speaker goes on, and term corrections apply to what every speaker said.
- The speaker model (about 11 MB) is downloaded the first time, after you agree (`--download-model`). `--count N` says how many people speak.
- Each segment's phrases are now saved with their times as it is transcribed; that is what the speakers are matched to. A recording made before this version has none, so `seatmate speakers --retime` transcribes it again for them first.
- `seatmate status` shows how many speakers were told apart.

## 0.5.0 (2026-12-21)

- **Export a finished recording** as a small folder for keeping or sharing, for example in a team's meeting folder on a shared drive. Say "export the recording", or use `/seatmate:export` or `seatmate export`. The folder gets:
  - one audio file, `<folder name>.m4a`: all segments joined and the volume evened out, about 15 MB per hour instead of 115 MB of WAV segments;
  - the transcript arranged for reading: a header that says what the file is, each section under its position in the audio file (with the clock time next to it), and sentences that the two-minute segments cut in half joined again.
- Misheard names and terms can be corrected in the exported transcript. Claude lists them, you confirm, and only those terms are replaced: sentences are never reworded, the exported transcript lists what was corrected, and `transcript.md` keeps the words as they were recognized.
- `seatmate export-folder <path>` chooses where exports go. `{year}` in the path stands for the year of each event, so `…/Meetings/{year}` files each recording under its year. The folder before `{year}` must exist, so a drive that is not connected never gets a stray local copy.
- Exporting again updates the same folder and leaves other files in it alone. A folder of the same name that already holds another recording is not overwritten: the export goes to `<name>_2`.
- The summary is copied only when you ask (`--summary`). The file names, extra empty folders (for photos, say) and the audio bitrate are settings in `config.json`: `export_transcript_name`, `export_summary_name`, `export_extra_folders`, `export_audio_kbps`.
- `seatmate status` shows where the latest recording was exported to.
- The recording's own folder is not changed by an export. Nothing is exported unless you ask, and exporting to a cloud-synced folder uploads the audio and the transcript: `seatmate export-folder` says so when you choose one.

## 0.4.1 (2026-12-15)

- When you pick the recordings folder in a folder picker, Claude now offers to save in a new `Seatmate` folder inside the folder you picked, instead of putting each recording's folder straight into it. A picker only offers folders that exist, so before this you could not choose a `Seatmate` folder that was not there yet. An empty folder, a folder already named `Seatmate` and a path you type are used as they are.

## 0.4.0 (2026-12-15)

- **Recordings now go to one recordings folder**, `~/Seatmate` by default, instead of the folder Claude Code was opened in. Where you happen to open Claude no longer decides where a recording ends up, and a recording started in the desktop app without a project folder is no longer deleted together with that session.
- The first time, Claude asks once where recordings and transcripts should be saved: the `Seatmate` folder (the default) or a folder you choose. Change it later with `seatmate folder <path>`, or by asking Claude. The warning about cloud-synced folders and git repositories now comes when you choose the folder, not when a recording is about to start.
- `seatmate start <name> --here` records in the current folder, as every recording did before 0.4.0.
- New commands: `seatmate folder` (show or choose the recordings folder), `seatmate transcript` and `seatmate live` (print the transcript or the live caption sentences; `--minutes N` prints the last N minutes), `seatmate summary` (print the summary; `--write` saves the text on standard input as `summary.md`) and `seatmate reveal` (show the latest recording in Finder). Claude reads and saves through these commands, so it does not need access to the recordings folder itself.
- `seatmate doctor` shows the recordings folder.
- **Upgrading**: recordings you already have stay where they are, and `seatmate resume` still continues the latest one in its own folder.

## 0.3.1 (2026-12-15)

- The descriptions shown in the plugin list, the marketplace, the skill list and the slash-command menu are now in English. The skill still lists its Chinese trigger phrases (「開始錄音」 and so on), so asking in Chinese works as before.
- The skill's instructions and the slash commands are now written in English too. Claude still replies in your language.

## 0.3.0 (2026-12-15)

- **Renamed**: the plugin `meeting-notes` is now `seatmate`. It is meant as a companion in the next seat: during a meeting, seminar, lecture or talk you can discuss what is being said with Claude while it is still going on. The terminal command is now `seatmate`, and the slash commands are now `/seatmate:start` and so on.
- **Upgrading** (if you installed meeting-notes before):
  1. `/plugin uninstall meeting-notes@plugins`
  2. `claude plugin marketplace update plugins`
  3. `/plugin install seatmate@plugins`
  4. If you created the terminal command: `rm "$(brew --prefix)/bin/meeting-notes"`, then ask Claude to "check seatmate" to create the new one.
- The first time the new version runs, it moves your settings from `~/Library/Application Support/meeting-notes` (or `meeting-scribe`) to `seatmate` and rebuilds the recorder under its new name (a few seconds). Your event folders are not affected.
- Everything the plugin prints is now in English: command output, the live caption header (for example `Captions | auto | large-v3-v20240930 | REC 00:12:31 | Ctrl+C ends captions`), `doctor` results, macOS notifications, the session-start note and the recorder's log. Claude still answers in your language, and Chinese speech is still transcribed as Chinese.
- The markers written into `transcript.md` are in English too, for example `(recording resumed)` and `(nothing was recognized in this segment)`. Transcripts recorded before 0.3.0 keep their Chinese markers.
- The README shows an illustration of a session: a Claude Code window with the conversation next to live captions in its terminal pane.
- The install steps no longer say the repository is private. It is public, so no collaborator access or `gh auth login` is needed.
- Examples in the README, the skill and the tests use neutral sample content.

## 0.2.1 (2026-12-15)

- Fixed: when settings are moved over from meeting-scribe, an existing but empty new settings folder no longer blocks the move. Before, the move was skipped and the settings looked lost.
- Tests always use a temporary settings folder and never touch the real `~/Library/Application Support/meeting-notes`.
- The READMEs are now in English, structured after Cursor's plugin READMEs.

## 0.2.0 (2026-12-15)

- **Renamed**: the plugin `meeting-scribe` is now `meeting-notes`, and its marketplace is now `plugins` (repo `wctseng99/plugins`). The terminal command `scribe` is now `meeting-notes`, and the slash commands are now `/meeting-notes:start` and so on.
- **Upgrading** (if you installed meeting-scribe before):
  1. `/plugin uninstall meeting-scribe@meeting-scribe`
  2. `/plugin marketplace remove meeting-scribe`
  3. `/plugin marketplace add wctseng99/plugins`
  4. `/plugin install meeting-notes@plugins`
- The first time the new version runs, it moves your settings from `~/Library/Application Support/meeting-scribe` to `meeting-notes` and rebuilds the recorder under its new name (a few seconds). Your event folders are not affected.
- New: when you open a new Claude Code session, Claude gets a one-line reminder if a recording is running, a recording was paused or ended unexpectedly in the last 12 hours, or some segments are still waiting to be transcribed (SessionStart hook). Otherwise it prints nothing.
- `meta.json` now records `status_changed_at`.
- The skill is split into the main flow (`SKILL.md`) and two references: answering questions, and setup and troubleshooting.
- Added the MIT license.

### Known issues

1. If the app is interrupted between writing a transcript segment and marking it done, that segment may appear twice after a restart.
2. Captions are de-duplicated by text, so a sentence the speaker really does repeat (for example "Thank you.") is recorded only once in `live.md`.
3. Captions redraw the whole history on every update, so they slow down during long recordings.
4. If the live transcriber fails as soon as it starts, the caption window closes without showing why.
5. With two caption windows open, the older one cannot be stopped and the microphone stays on.
6. When a recording stops, the command waits 5 seconds for the caption window to exit, and the caption window also waits up to 5 seconds for its transcriber, so the outer wait can run out first.
7. Some `doctor` options print a stack trace when Homebrew or ffmpeg is missing or the build fails.
8. Resuming a recording whose event folder has been moved, or reading a malformed `config.json`, prints a stack trace.
9. Transcribing a single segment has no time limit.
10. If the recorder is force-quit, the header of the last segment may be incomplete.
11. A failed start leaves an empty event folder behind, and that folder still counts as the latest event.
12. The 4-hour limit is counted from each start or resume, not across the whole event.

## 0.1.1 (2026-12-14)

- Filtered out sentences Whisper invents during silence (for example 「ご視聴ありがとうございました」, "thanks for watching", and Amara.org subtitle credits), in both the transcript and the live captions.

## 0.1.0 (2026-12-14)

- First release: recording with a native recorder (AVAudioEngine), live captions, background transcription, automatic Chinese/English detection with conversion to Traditional Chinese, automatic stop after a long silence or 4 hours of recording, macOS notifications, keeping the Mac awake while recording, an environment check, and a Claude skill with 7 slash commands.
