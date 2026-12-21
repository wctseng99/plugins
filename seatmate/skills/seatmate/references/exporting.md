# Exporting a recording

`seatmate export` saves the latest recording as a small folder for keeping or sharing, for example in a team's meeting folder on a shared drive:

- one audio file, `<folder name>.m4a`: all segments joined, the volume evened out, about 15 MB per hour;
- the transcript arranged for reading: a header that says what the file is, each section under its position in that audio file, and sentences that the two-minute segments cut in half joined again;
- any extra folders set in `config.json`, created empty.

The recording's own folder is not changed and stays where it is.

## Steps

1. Run `seatmate status`. Export only when the recording is stopped or paused and it says `Transcription: finished`. If it is still recording, ask before you stop it.
2. Run `seatmate export-folder`. When it says `not set`, ask the user where exports should go and run `seatmate export-folder "<path>"`. `{year}` in the path stands for the year of each event, for example `/Volumes/Team/Meetings/{year}`; the folder before `{year}` must exist. Relay the note about a cloud-synced folder: exporting there uploads the audio and the transcript.
3. When several people spoke and `seatmate status` has no `Speakers:` line, ask whether the user wants the speakers in the exported transcript. On a yes, follow [speakers.md](speakers.md) first.
4. Read the whole transcript with `seatmate transcript` and list the names and technical terms that were clearly misheard, each with what it should be. Show the list to the user and let them change it before you export. Only whole terms: never reword a sentence. When there are none, say so and leave out `--fixes`.
5. If `seatmate summary` prints a summary, ask whether to include it, and add `--summary` only on a yes. Do not write a summary just for the export unless the user asks for one.
6. Export, sending the corrections the user agreed to on standard input:

   ```bash
   seatmate export --fixes <<'SEATMATE_FIXES'
   cooper netties => Kubernetes
   Edeka => Etica
   SEATMATE_FIXES
   ```

7. Tell the user the folder and the files it printed, and relay every `Not found, so not corrected` line.

## Corrections

- One per line, as `wrong => right`. Spell `wrong` exactly as the transcript has it: it is case-sensitive, and a term is not replaced inside a longer word.
- They are applied in order, to the exported transcript only, and to what every speaker said when the speakers are labelled. `transcript.md` keeps the words as they were recognized, and the exported transcript lists what was corrected.
- Do not guess a term you cannot work out. Leave it, or, if the user agrees, mark it, for example `Somal Fluids => Somal Fluids (to confirm)`, with the note in the user's language.

## Exporting again

Exporting the same recording again updates the audio and the transcript in the same folder and leaves the other files there (photos, notes) alone. A folder of the same name that already holds another recording is never overwritten: the export goes to `<name>_2`. `seatmate export --to "<path>"` exports into another folder once, without changing the export folder.
