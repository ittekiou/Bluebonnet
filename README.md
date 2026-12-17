# 🐝 Bee's Bluebonnet

From Hatena to Bluesky.

爺が書く。蜂が運ぶ。

配送元：[こえと言葉のブログ](https://jimt.hatenablog.com/)（公開RSS）
配送先：[Rooom](https://bsky.app/profile/chelry.substack.com)

Antverseの配送コードを移植した独立配送便。台帳・認証情報は独立。記事の生成、返信、フォロー、いいねは行わない。

## 起動手順

1. Actions の Bluebonnet ワークフローを dry-run で実行し、RSS取得を確認。
2. init で既存記事を台帳に登録（投稿なし）。
3. Repository secrets に BSKY_HANDLE と BSKY_APP_PASSWORD を設定。パスワードは専用のものを発行し、コードやチャットには書かない。
4. 新記事を公開し、dry-run で配送予定を確認。
5. deliver で手動配送。最大3件。青空のリンクカードと台帳を確認。
6. 手動試験成功後、Cloudflareから30分間隔で workflow_dispatch（mode: deliver）を設定する。

定時起動は未設定。RSS取得・実配送は未試験。
