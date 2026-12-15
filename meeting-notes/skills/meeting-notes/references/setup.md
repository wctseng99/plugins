# 第一次使用與疑難排解

## 環境檢查

執行 `meeting-notes doctor`，把每一項結果簡短轉述給使用者，再依失敗的項目處理：

- **缺工具**（ffmpeg、whisperkit-cli、opencc）：列出缺的名稱，問使用者同意後才執行 `brew install <名稱>`。
- **沒有 Homebrew**：給使用者 doctor 印出的安裝指令，請他們自己在終端機執行（要輸入密碼），你不要代為安裝。
- **缺語音模型**：告訴使用者要下載約 1.5 GB，同意後才執行 `meeting-notes doctor --download-model`（要幾分鐘，在背景執行）。
- **錄音程式無法準備**：請使用者執行 `xcode-select --install`。

## 麥克風

- 使用者同意後，可以執行 `meeting-notes doctor --mic-test` 錄 3 秒測試麥克風。
- 音量太低、錄到完全無聲，或開始錄音時說「沒有收到任何聲音資料」：多半是麥克風權限沒開。請使用者到「系統設定 → 隱私權與安全性 → 麥克風」，允許正在用的 App（Terminal、iTerm、Claude、VS Code 各要允許一次）。
- 輸入裝置是 iPhone 時，請使用者到控制中心或「系統設定 → 聲音 → 輸入」切換。

## 終端機指令

問使用者要不要在任何終端機都能直接打 `meeting-notes`（例如 `meeting-notes stop`），同意才執行 `meeting-notes doctor --install-link`。
