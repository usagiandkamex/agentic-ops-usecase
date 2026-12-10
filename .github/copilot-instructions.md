---
applyTo: '**'
---

# リポジトリ共通 Copilot 指針

本リポジトリ `agentic-ops-usecase` は、GitHub Copilot を中心とした **Agentic IT Ops** の
ユースケースとエージェント定義を集約する **Public リポジトリ** です。

## 言語

- ドキュメント（README・説明文）は **日本語** で記述する。
- コードやスクリプト内のコメントは **英語** を基本とする。

## セキュリティ / 公開ポリシー（最重要）

- 本リポジトリは公開されている。**機密情報・個人情報（PII）を絶対に含めない**。
- サブスクリプション ID・テナント ID・リソース名・IP・メールアドレス・シークレット等は
  実値を書かず、必ずプレースホルダ（`<SUBSCRIPTION_ID>`, `<TENANT_ID>`,
  `<RESOURCE_GROUP>`, `<RESOURCE_NAME>`, `<REGION>` など）を使用する。
- 機密値はローカルの `.env` / `appsettings.local.json` 等に置き、`.gitignore` で除外する。

## Azure 操作の方針

- Azure リソースの照会・分析は **Azure MCP ツールを優先** して利用する。
- Azure MCP が利用できない場合は **Azure CLI (`az`)** を代替として提示する。
- 破壊的操作（削除・変更・デプロイ）は実行前に必ずユーザーへ確認する。
- 既定では **読み取り専用（分析）** を前提とする。

## リポジトリ構成

- `docs/` : 共通ドキュメントとユースケース雛形。
- `.github/agents/`・`.github/skills/`・`.github/instructions/` : VS Code（Copilot ハーネス）と GitHub Copilot app が共有するエージェント・入口スキル・指針。
- `usecases/<name>/` : ユースケース単位の説明・レポートテンプレート・同梱ツール。
- MCP の共有設定はルート `.mcp.json`。実行環境と制限は [共通設定](../docs/copilot-clients.md) に従う。
- 分析を開始する際も、対応する `.github/instructions/<NNN>-*.instructions.md` を明示して読み込む。パス別の自動適用だけに依存しない。
- 質問・承認は実行ホストで利用可能な質問ツールを優先し、未提供なら番号付き選択肢で回答を待つ。エディター固有ツールを必須にせず、未回答・キャンセルを承認とみなさない。
- 本文中の `read_file` / `create_file` / `replace_string_in_file` は特定エディターのツール名を必須とする指定ではなく、ホストの `read` / `edit` による読取・新規作成・既存編集を意味する。利用可能な同等ツールで「初回のみ作成・以降編集」等の契約を守る。同等ツールが無ければ停止し、端末・生成スクリプトへ迂回しない。`run_in_terminal` も `execute` の端末実行を指し、許可された用途は各指針に限定する。

## 共通指針と個別仕様の分離（徹底）

- 本ファイル（`.github/copilot-instructions.md`）には **全ユースケース共通の指針のみ** を記述する。
- **特定ユースケースにのみ適用される仕様**（レポート出力先・テンプレート・成果物の作り方など）は
  本ファイルに書かず、該当ユースケースの
  `.github/instructions/<NNN>-*.instructions.md`（`applyTo` で対象パスを限定）に記述する。
  - 例: ユースケース 001 のレポート出力仕様は
    [.github/instructions/001-azure-ops.instructions.md](instructions/001-azure-ops.instructions.md) を参照。

## 執筆スタイル

- 簡潔・実用的に。手順は番号付きリスト、観点は箇条書きで示す。
- 新規ユースケースは [docs/usecase-template.md](../docs/usecase-template.md) に従う。
