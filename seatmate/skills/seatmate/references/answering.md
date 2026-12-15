# Answering from the transcript

Run `seatmate status` to find the event folder (the `Folder:` line). It contains:

- `live.md`: sentences confirmed by the live captions, each line starting with the time. The most recent source.
- `transcript.md`: the full transcript. `## HH:MM:SS` marks when each segment starts. Better quality, but up to a little over two minutes behind.
- `summary.md`: your summary (only after you have written one).

## "What is the speaker saying now?"

Read the last few minutes of `live.md` (for example `tail -n 40`) and the last one or two segments of `transcript.md`. Answer in two or three sentences.

## "What were the key points just now?"

Read the last 5 to 10 minutes of the transcript and list the key points. If the user gives a range, use it.

## "Help me write a question"

From the transcript and what the user cares about, draft questions that can be read aloud as they are, in the language the speaker is using. After each question, add one sentence in the user's language on why it is worth asking.

## "Summarize"

Read the whole transcript and write `summary.md` in the event folder. With several speakers or sessions, summarize each one (topic, key points, figures, Q&A), then list what they have in common. Tell the user where the file is and give a short recap.

## Errors in the transcript

- Names and technical terms are often misheard, for example Kubernetes as "cooper netties". Work out the intended word from context and mark what you are unsure about. Never add content that is not in the transcript.
- Report `(nothing was recognized in this segment)` and `(transcription failed for this segment…)` to the user as they are. Before 0.3.0 these two markers were written in Chinese: 「（這段沒有辨識到內容）」 and 「（這段轉錄失敗…）」.
