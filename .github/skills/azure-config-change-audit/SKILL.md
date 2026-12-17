---
name: 'azure-config-change-audit'
description: 'Azure Firewall と Firewall Policy の構成変更を READ 比較し、既存 Portal 画面の根拠付き未投稿 Issue を作成する。'
---

## 起動と委譲

VS Code（Copilot ハーネス）と GitHub Copilot app 用の入口。`azure-config-change-audit` を選択済みなら本文をそのまま実行する。それ以外は `agent` で同エージェントに利用者の入力と本本文を渡す。見つからなければ代行せず停止する。委譲前には質問せず、対象・保存先・実行承認は委譲先が確認する。

対話利用では環境変数の事前設定は不要。委譲先が入力済みの内容を再利用し、不足しているサブスクリプション ID・RG 名を尋ねてから、READ と保存先の実行承認を得る。

## 実行

指定した単一 RG の Azure Firewall、Firewall Policy、Rule Collection Group と配下ルールを、[仕様版 1](../../../usecases/006-azure-config-change-audit/specification.md) の契約に従って読み取り、同梱ツールでローカルに記録・比較する。初回は記録のみ。次回以降は直近の同一スコープ・同一契約の成功記録と比較する。失敗や不完全な取得は判定不能として停止する。

既知の差分だけを、実名と変更前後値を含む**未投稿** Issue Markdown として非公開の実行フォルダーに保存し、チャットでは匿名化した要約と保存場所を示す。確認できた既存 Portal 画面の出典・確認日・表示言語を添え、未確認の項目は推測しない。共有前に下書きの機密情報を確認する。Azure の変更、Issue 投稿、自動 Git 操作、定期実行はしない。
