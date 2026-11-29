# 資安政策

## 支援的版本

只有 `main` 與正式站 <https://running-shoes.fly.dev> 目前部署的版本會收到修正，舊的 tag 不另外修補。

## 回報漏洞

請**不要**開公開的 issue、PR 或討論。請用 GitHub 的私下回報：

**[Security → Report a vulnerability](https://github.com/Teng91/running-shoes/security/advisories/new)**

請盡量附上：

- 影響的範圍：哪個 API、頁面、workflow 或檔案
- 重現步驟或最小的 PoC
- 你判斷的影響，例如可以讀到別人的資料、繞過限流或拿到 secret

這是個人維護的 side project，會盡力在 7 天內回覆。確認的問題會以規格（`docs/specs/`）與回歸測試修正，
上線後在 [CHANGELOG.md](CHANGELOG.md) 的 Security 段落說明；回報者願意的話會在 advisory 中致謝。

## 測試規範

- 只用自己的帳號測試，不要存取、修改或刪除別人的資料。正式站是邀請制註冊；所有功能都可以照
  [README](README.md) 的「快速開始」在本機執行，不需要正式站帳號。
- 不要做阻斷服務、大量自動化請求或社交工程。正式站只有一台小機器，而且有限流。
- 不要嘗試讀取 GitHub Actions 的 secret、Fly 機器，或下載後破解異地備份的 artifact。

## 範圍

- 包含：這個 repo 的程式碼與 workflow，以及正式站。
- 不包含：第三方服務本身（Fly.io、GitHub、OpenRouter、Gmail、Strava）的漏洞，請直接回報給該服務。

## English

Please report vulnerabilities privately through
[GitHub private vulnerability reporting](https://github.com/Teng91/running-shoes/security/advisories/new),
not in public issues. Test only with your own account (or a local instance), and do not run
denial-of-service tests or try to access secrets, other users' data or the encrypted backups.
