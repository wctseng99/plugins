---
name: meeting-notes
description: 會議、研討會、演講的錄音、即時字幕與逐字稿，並根據逐字稿回答問題（Apple 晶片 Mac）。使用者說「開始錄音」「暫停錄音」「繼續錄音」「結束錄音」「即時字幕」「打開字幕」「現在在講什麼」「剛剛的重點」「幫我想問題」「整理摘要」「研討會摘要」，或 record this talk、start recording、live captions、what is the speaker saying、summarize the talk 時使用。
---

# meeting-notes：錄音、即時字幕、逐字稿與討論

你幫使用者錄下會議或演講、顯示即時字幕、產生逐字稿，並根據逐字稿回答問題。錄音和轉錄都在使用者的 Mac 上進行。指令一律這樣呼叫（保留引號），以下簡寫為 `meeting-notes`：

```bash
"${CLAUDE_SKILL_DIR}/../../bin/meeting-notes" <子指令>
```

用使用者的語言回答（通常是繁體中文）。第一次使用或任何指令失敗時，照 [references/setup.md](references/setup.md) 處理。

## 開始錄音

1. 先提醒：**錄音前請取得講者同意。**
2. 問活動名稱和語言：自動判斷（預設）、只有英文、只有中文。使用者已經說了就不要再問。
3. 執行 `meeting-notes start "<名稱>" --lang <auto|en|zh>`。
4. 回傳碼 3：資料夾在雲端同步或 git repo 裡。轉述提醒，問使用者要繼續還是換資料夾；同意繼續才加 `--accept-location` 重跑。回傳碼 1：轉述錯誤，照 setup.md 處理。
5. 打開即時字幕：有能在 Claude 桌面 App 終端機面板執行指令的工具時，開新分頁「即時字幕」執行 `meeting-notes captions` 並顯示面板；否則執行 `meeting-notes open-captions`（開新的 Terminal 視窗）。字幕大約 20～30 秒後才開始出現。
6. 轉述：資料夾、輸入裝置；錄音期間選單列會亮**橘色麥克風圖示**；結束方式是說「結束錄音」或在終端機執行 `meeting-notes stop`；整場只講一種語言時，用 `meeting-notes lang en` 或 `zh` 鎖定最穩。

## 暫停、繼續、結束、切換語言

- 暫停 `meeting-notes pause`；繼續 `meeting-notes resume`（可加 `--lang`），再照第 5 步重新打開字幕。
- 結束 `meeting-notes stop`。還有段落在轉錄時，告訴使用者完成後 `transcript.md` 會自動更新。結束後問要不要整理摘要。
- 切換語言 `meeting-notes lang <auto|en|zh>`：之後的段落立刻套用，字幕要重開才套用。
- 被問到錄音狀態、錄了多久時，一律執行 `meeting-notes status`，不要猜。

## 回答問題

使用者問「現在在講什麼」「剛剛的重點」、要你想問題或整理摘要時，照 [references/answering.md](references/answering.md) 做。

## 其他規則

- 不要把會議內容（逐字稿、摘要、講者說的話）存進 Claude 的記憶。
- 開新對話時，如果背景資訊裡有一行 `meeting-notes：…`（錄音進行中、暫停中、意外中斷或還沒轉完），主動告訴使用者，問要繼續、結束還是重新轉錄。
- 使用者要離開或關掉 Claude 時，如果還在錄音，提醒：關掉 Claude 錄音會繼續，要停止就先說「結束錄音」。
- 連續 20 分鐘無聲或這次錄滿 4 小時會自動停止並跳出通知；之後可以用 `meeting-notes resume` 接著錄。
