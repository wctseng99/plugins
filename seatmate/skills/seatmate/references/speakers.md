# Who said what

`seatmate speakers` tells the voices in the latest recording apart and puts them on the transcript as `Speaker A`, `Speaker B` and so on. It runs on the user's Mac and takes a few seconds. `transcript.md` is not changed: the speakers are put on when the transcript is read (`seatmate transcript`) or exported.

It finds voices, not people. A name always comes from the user, and seatmate keeps no voice profile: the next recording starts with letters again.

## Steps

1. Run `seatmate speakers`. Add `--count N` when the user has said how many people speak.
2. Exit code 4: the speaker model is not on this Mac yet. Say that it is a download of about 11 MB, and rerun with `--download-model` only after the user agrees.
3. Exit code 5: the recording was transcribed before seatmate 0.6.0, so it has no phrase times. Say that it has to be transcribed again (about a minute for every ten minutes recorded; `transcript.md` stays as it is), and rerun with `--retime` only after the user agrees.
4. It prints each speaker with how long they spoke and two things they said. Show the user that list and ask who is who.
5. Name them with `seatmate speakers --name A=Ann --name "B=Ben Lee"`. `--name A=` takes a name off again.

## Names

- When the user has told you who is attending, or the transcript makes it plain (someone is addressed by name and answers, or introduces themselves), you may propose who each speaker is. Say that it is your guess, and name a speaker only after the user confirms.
- When two letters turn out to be the same person, give both the same name: they then read as one speaker.
- Names stay with this one recording. Never save who the speakers are, or what they sound like, to Claude's memory.

## During a recording

- The labels cover what is transcribed so far, so up to about two minutes behind. `live.md` never has speakers.
- They are not updated by themselves. When the user asks who said something, run `seatmate speakers` again, then read the transcript. Letters and names stay with the same person from one run to the next.
- They are provisional: as more is recorded, some lines move to another speaker. Say so when you tell the user who said something, and for anything that matters (who agreed to do what), tell the user to check again after the event.
- After `seatmate stop`, run it once more. That run has heard the whole event, and it is the one to use for the summary and the export.

## Reading a labelled transcript

- A line may be under the wrong speaker, above all short replies ("yes", "mm") and people talking over each other. Do not present a label as certain, and do not build a conclusion on a single short line.
- In a summary, say who made each point or took each task when the speakers are named. With letters only, keep the letters: never turn a letter into a name yourself.
- `seatmate transcript --plain` reads the transcript without speakers, and `seatmate speakers --remove` takes them off for good, for example when the user finds them more wrong than right.
