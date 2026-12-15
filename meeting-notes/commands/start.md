---
description: 開始錄音並打開即時字幕
argument-hint: '[活動名稱] [--lang auto|en|zh]'
allowed-tools: Bash
---

先做 meeting-notes 技能「開始錄音」的第 1、2 步（提醒取得講者同意；$ARGUMENTS 沒給活動名稱或語言時再問）。然後執行：

```bash
"${CLAUDE_PLUGIN_ROOT}/bin/meeting-notes" start $ARGUMENTS
```

活動名稱有空白時要加引號。接下來照 meeting-notes 技能處理回傳碼、打開字幕並回覆使用者。
