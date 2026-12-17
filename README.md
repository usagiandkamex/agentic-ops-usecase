# agentic-ops-usecase

**Agentic IT Ops** のユースケースと、それを実現する GitHub Copilot エージェント・スキル・インストラクションを集約する Public リポジトリです。

IT 運用（Ops）の実務課題を、GitHub Copilot を中心としたエージェントでどう解決するかを、再利用可能な形でまとめることを目的としています。対象システムとして Azure を想定するケースを含みます。

## 🎯 目的

- IT Ops の具体的なユースケースを、手順とエージェント定義つきで蓄積する。
- VS Code（Copilot ハーネス）と GitHub Copilot app で共通のエージェント / スキル / インストラクションを利用できる形にする。
- 誰でも参照・再利用できるよう、公開前提で機密情報・個人情報を含めずに整備する。

## 📁 リポジトリ構成

```text
.
├── README.md                       このファイル(概要とユースケース索引)
├── LICENSE                         MIT ライセンス
├── CONTRIBUTING.md                 コントリビューションガイド
├── .mcp.json                       両クライアント用 MCP 構成（mcpServers）
├── .github/                        両クライアントが検出するカスタマイズ
│   ├── copilot-instructions.md     リポジトリ共通の Copilot 指針
│   ├── agents/                     カスタムエージェント (<NNN>-*.agent.md)
│   ├── skills/                     スラッシュコマンド (<name>/SKILL.md)
│   └── instructions/               インストラクション (<NNN>-*.instructions.md)
├── docs/
│   ├── copilot-clients.md          両クライアントの設定・移行・受け入れ確認
│   └── usecase-template.md         ユースケースの雛形
└── usecases/
    ├── 001-azure-resource-analysis/       ユースケースの説明・索引(README)
    ├── 002-config-inventory-vulnerability/ ユースケースの説明・索引(README)
    ├── 003-network-access-evaluation/      ユースケースの説明・索引(README)
    ├── 004-availability-report/            ユースケースの説明・索引(README)
    ├── 005-azure-retirement-report/        ユースケースの説明・索引(README)
    └── 006-azure-config-change-audit/       ユースケースの説明・索引(README)
```

> エージェント・インストラクションは `<NNN>-` プレフィックスでユースケースを紐付けます。スキルはコマンド名と同じディレクトリ名に置きます。`usecases/<NNN>-<name>/README.md` は人が読む索引です。

## 📚 ユースケース一覧

| ユースケース | 概要 | リンク |
| --- | --- | --- |
| 001 Azure リソース分析 | Azure Well-Architected Framework の5本柱（信頼性・セキュリティ・コスト最適化・オペレーショナルエクセレンス・パフォーマンス効率）で Azure リソースを分析する | [usecases/001-azure-resource-analysis](usecases/001-azure-resource-analysis/README.md) |
| 002 構成管理棚卸・脆弱性検知 | 利用者責任リソースの OS/ランタイム/エンジン版数を読み取り専用で棚卸し、公開脆弱性情報（Defender の CVE・EOL）と照合して是正要否・パッチ適用可否を判定する | [usecases/002-config-inventory-vulnerability](usecases/002-config-inventory-vulnerability/README.md) |
| 003 ネットワークアクセス可否評価 | 対象リソース × パブリック IP/URL × 方向（インバウンド/アウトバウンド）の通信可否を、経路上の全制御レイヤ（NSG / App Service アクセス制限 / Azure Firewall+UDR / 境界 / PaaS FW）で読み取り専用に横断判定し、期待状態への変更提案（az/Bicep）を提示する | [usecases/003-network-access-evaluation](usecases/003-network-access-evaluation/README.md) |
| 004 Azure 定期稼働報告 | IPA「非機能要求グレード2018」の可用性・運用保守性項目に基づき、指定期間の可用性・SLA 達成状況・稼働率・インシデント・運用点検を読み取り専用で集計し、定期稼働報告を自動生成する | [usecases/004-availability-report](usecases/004-availability-report/README.md) |
| 005 Azure リタイア情報レポート | Azure リソースにはアクセスせず、公開情報（Microsoft Release Communications MCP / Azure Updates）からリタイア情報のみを収集し、リタイア日・影響度（決定論ルール）・対応策を、カテゴリ / 製品 / 影響度 / 時期でフィルタできる単一 HTML ＋ CSV にまとめる | [usecases/005-azure-retirement-report](usecases/005-azure-retirement-report/README.md) |
| 006 Azure 構成変更の検知・Azure Portal 照合 | 承認済み RG の Firewall 関連構成を記録・比較し、既知の差分と確認済み Portal 根拠を未投稿 Issue にまとめる | [usecases/006-azure-config-change-audit](usecases/006-azure-config-change-audit/README.md) |

> 新しいユースケースを追加したら、この表に1行追記してください。

## 🚀 使い方

1. 目的に近いユースケースを上の一覧から選び、その `README.md` を開く。
2. [両クライアントの設定手順](docs/copilot-clients.md)に従い、VS Code の **Copilot** セッション、または GitHub Copilot app でリポジトリのルートを開く。
3. 対応するエージェント（`.github/agents/`）を選択し、`/` メニューのスキル（`.github/skills/`）を実行する。スキル名・対象エージェントは各ユースケースの表を参照する。
4. 対象と実行内容を確認して承認する。Azure は読み取り専用、005 は公開情報のみを利用する。006 の実機証跡は公開リポジトリに追加しない。

> Local 専用の `.prompt.md` ではなく、両クライアントで共通の `SKILL.md` を入口にします。認証・権限・ツールの有効性はクライアントごとに確認してください。実機受け入れ確認の未実施項目も[設定手順](docs/copilot-clients.md#受け入れ確認)に記載しています。

## 🔄 Agentic Workflow の週次再コンパイル設定

`Recompile Agentic Workflows` は、週次または手動実行で生成ファイルを再コンパイルし、差分があれば PR を作成します。
`.github/workflows/` 配下の更新には通常の `GITHUB_TOKEN` では権限が足りないため、管理者が専用トークンを設定してください。

1. 対象をこのリポジトリに限定した Fine-grained PAT を作成し、以下の Repository permissions を付与する。
   - Contents: Read and write
   - Workflows: Read and write
   - Pull requests: Read and write
   - Issues: Read and write（`automation` ラベルの作成・更新用）
2. リポジトリの **Settings → Secrets and variables → Actions** に、Repository secret `RECOMPILE_TOKEN` として登録する。
3. 登録後、**Actions → Recompile Agentic Workflows → Run workflow** で手動実行し、差分がある場合に push と PR 作成が成功することを確認する。

ワークフローは `GH_TOKEN` と `actions/checkout` の `token` に同じ `RECOMPILE_TOKEN` を指定し、`git push`・`gh label create`・`gh pr create` の認証を統一しています。
`COPILOT_GITHUB_TOKEN` は `Documentation Sync` の Copilot CLI 用であり、再コンパイルには使用しません。トークンの実値はファイルに記載しないでください。

## 🔒 公開ポリシー

本リポジトリは **Public** です。サブスクリプション ID・テナント ID・リソース名・個人情報・シークレット等の実値は含めず、必ずプレースホルダを使用してください。詳細は [CONTRIBUTING.md](CONTRIBUTING.md) を参照してください。

## 🤝 コントリビューション

新しいユースケースの追加や改善を歓迎します。手順は [CONTRIBUTING.md](CONTRIBUTING.md) を参照してください。

## 📜 ライセンス

[MIT License](LICENSE) の下で公開されています。