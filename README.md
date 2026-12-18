# 台股選股小幫手（固定網址＋每日自動更新）

這是一個完全免費、免維護伺服器的台股盤後分析網頁：
- **盤中走勢**：內嵌 TradingView 即時走勢圖（延遲約 15 分鐘）。
- **盤後數據**：每天週一至週五台北時間 17:00，透過 GitHub Actions 自動抓取台灣證交所公開行情與 FinMind 資料，計算均線、KD、三大法人近 20 日買賣超、融資餘額、外資台指期未平倉與 5MA/20MA 策略回測，並自動更新到固定網址。

## 5 分鐘上線步驟

1. 註冊並登入 [GitHub](https://github.com/)，右上角點 `+` → **New repository**。
2. 專案名稱填 `tw-stock`（可自訂），權限選 **Public**，點 **Create repository**。
3. 解壓縮本壓縮檔後，將裡面的檔案上傳到專案中（注意：`.github/workflows/update.yml` 屬於隱藏資料夾，若網頁拖曳未上傳，可在 GitHub 網頁點 `Add file` → `Create new file`，檔名輸入 `.github/workflows/update.yml` 再貼上內容即可）。
4. 開啟固定網址：點專案上方的 **Settings** → 左側 **Pages** → Source 選 **Deploy from a branch** → Branch 選 **main**（資料夾選 `/ (root)`）→ **Save**。約 1～2 分鐘後就會產生永久網址：
   `https://<你的GitHub帳號>.github.io/tw-stock/`
5. 首次抓最新資料：點專案上方的 **Actions** → 左側選 **Update Taiwan Stock Data** → 右側點 **Run workflow** → **Run workflow**。等約 1 分鐘綠勾完成後，重新整理你的固定網址就是最新真實行情！

## 如何新增想看 K 線與回測的股票？

直接在 GitHub 網頁打開 `config.json` → 點右上角鉛筆圖示編輯 → 在 `tracked_stocks` 裡照格式加上股號與名稱並儲存，下次排程（或手動執行 Actions）就會自動納入深度分析。

> 若追蹤超過 25 檔個股，建議到 FinMind 官網申請免費 Token，再到 GitHub 專案的 `Settings → Secrets and variables → Actions` 新增名為 `FINMIND_TOKEN` 的 Secret，可大幅提高每小時抓取上限。
