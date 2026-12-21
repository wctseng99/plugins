# Answering from the transcript

Read the latest recording through the command, not with file tools: its folder is usually outside the folders this session may read.

- `seatmate live --minutes N`: the sentences the live captions confirmed in the last N minutes (the contents of `live.md`), each line starting with the time. The most recent source.
- `seatmate transcript --minutes N`: the last N minutes of the transcript (`transcript.md`). `## HH:MM:SS` marks when each segment starts. Better quality, but up to a little over two minutes behind. Without `--minutes` it prints the whole transcript.
- `seatmate summary`: the summary you saved earlier (`summary.md`), if there is one.
- When the speakers are labelled, `seatmate transcript` starts each line with its speaker. A label can be wrong: read [speakers.md](speakers.md) before you say who said something.

Minutes are counted back from the latest sentence or segment, so they also work after the recording has stopped.

## "What is the speaker saying now?"

Run `seatmate live --minutes 3` and `seatmate transcript --minutes 5`. Answer in two or three sentences.

## "What were the key points just now?"

Read the last 5 to 10 minutes of the transcript and list the key points. If the user gives a range, use it.

## "Help me write a question"

From the transcript and what the user cares about, draft questions that can be read aloud as they are, in the language the speaker is using. After each question, add one sentence in the user's language on why it is worth asking.

## "Summarize"

Read the whole transcript with `seatmate transcript`. With several speakers or sessions, summarize each one (topic, key points, figures, Q&A), then list what they have in common. Save the summary by sending the Markdown to `seatmate summary --write` on standard input:

```bash
seatmate summary --write <<'SEATMATE_SUMMARY'
# <event name>: summary

...
SEATMATE_SUMMARY
```

The command prints where `summary.md` was saved. Tell the user where the file is and give a short recap.

## Errors in the transcript

- Names and technical terms are often misheard, for example Kubernetes as "cooper netties". Work out the intended word from context and mark what you are unsure about. Never add content that is not in the transcript.
- Report `(nothing was recognized in this segment)` and `(transcription failed for this segment…)` to the user as they are. Before 0.3.0 these two markers were written in Chinese: 「（這段沒有辨識到內容）」 and 「（這段轉錄失敗…）」.
