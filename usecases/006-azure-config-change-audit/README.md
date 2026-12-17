# ユースケース: Azure 構成変更の検知・Azure Portal 照合

## 概要

承認された単一 Azure リソースグループの Firewall、Firewall Policy、Rule Collection Group と配下ルールを読み取り、ローカルな前回記録と比較します。差分がある場合は、既存 Azure Portal 画面の確認可能な根拠を添え、**未投稿** Issue Markdown を作成します。

初回は記録のみ、2 回目以降は直近の互換性のある成功記録と比較します。対象外の設定や、取得期間中のすべての同時変更を網羅するものではありません。

## 背景 / 目的

- 構成変更を継続的に確認する際の、取得・比較・証跡整理の手間を減らす。
- 実データをこの公開リポジトリに含めず、実運用では別途承認した非公開の Git 保管先で証跡を管理できるようにする。

## 前提条件

- VS Code（Copilot ハーネス）または GitHub Copilot app。[共通環境](../../docs/copilot-clients.md)に従う。
- 実行ホストの Python 3.11 以上、Git、Azure CLI、および対象 RG の必要な READ 権限。利用者が事前に Azure CLI で認証する。CLI の既定サブスクリプションは使用しない。
- Azure 取得と保存先について、実行ごとに明示承認する。Azure に変更を加えない。MCP の追加設定、定期実行、Issue 投稿は不要。

## 利用するエージェント

| 種別 | ファイル | 呼び出し | 役割 |
| --- | --- | --- | --- |
| エージェント | [006-azure-config-change-audit.agent.md](../../.github/agents/006-azure-config-change-audit.agent.md) | `azure-config-change-audit` | 承認、ツール実行、Portal 根拠の照合、下書き |
| スキル | [SKILL.md](../../.github/skills/azure-config-change-audit/SKILL.md) | `/azure-config-change-audit` | エージェントへの入口 |
| 指針 | [006-config-change-audit.instructions.md](../../.github/instructions/006-config-change-audit.instructions.md) | 明示読込 | 実行・公開の制約 |
| 同梱ツール | [audit.py](tools/audit.py) | エージェントが実行 | ARM GET、記録、検証、比較 |

## 手順

1. `/azure-config-change-audit` を起動する。エージェントが不足しているサブスクリプション ID・RG 名を尋ねる。起動時に指定済みなら再入力は不要。対象、保存先（未指定なら既定）、Azure READ とローカル記録を確認し、実行を承認する。**対話利用では環境変数の事前設定は不要**。値を対話に入力しない場合は、下記の直接実行を選べる。
2. ツールは対象 RG だけを取得し、完了したスナップショットと比較結果を記録する。一時的な Azure アクセス障害では、同じページの取得を初回込みで最大 3 回試す。権限拒否など再試行の対象外のエラーや、再試行後も取得できない場合は `indeterminate` として失敗を報告し、削除や変化なしに変換しない。最初の取得成功時は `no_baseline`、比較できる場合は `no_changes` / `changes_detected` を返す。
3. `changes_detected` の場合のみ、実名と変更前後値を含む未投稿 Issue 下書きを実行フォルダーに保存する。エージェントは既存 Portal 画面を調査し、確認済み項目だけを出典・確認日・表示言語付きで下書きに追記する。確認できない項目は推測せず「未確認」とする。チャットには匿名化した要約と保存場所のみを示す。

### ツールの直接実行

エージェントを使わず直接実行する場合は、対象と保存先を確認し、同じ PowerShell でスコープを一時的な環境変数に指定して実行する。別の端末や Copilot セッションへの引き継ぎは前提としない。変数の値や実機情報を共有ログや公開ファイルに記載しない。ツールは Azure CLI の既存認証で取得したトークンを使って ARM に HTTPS GET する。実行ホストの環境変数・プロセス情報・監査ログにも適切なアクセス制御が必要。

```powershell
$env:AUDIT_SUBSCRIPTION_ID = '<SUBSCRIPTION_ID>'
$env:AUDIT_RESOURCE_GROUP = '<RESOURCE_GROUP>'
python .\usecases\006-azure-config-change-audit\tools\audit.py --approved
```

既定保存先は `usecases/006-azure-config-change-audit/reports/audit/`。明示的に承認した既存の外部ローカルディレクトリを使用する場合:

```powershell
python .\usecases\006-azure-config-change-audit\tools\audit.py --approved --external-store '<PRIVATE_EVIDENCE_DIRECTORY>' --confirm-external
```

外部保存先はこの公開リポジトリや同じ Git リポジトリの別 worktree の外に置く。ツールは保存先のリモートの非公開性を検証しない。利用者が実行前に保存先の機密区分・アクセス権・同期先を確認する。別途管理する非公開 Git リポジトリでは追跡済み記録も比較元として使えるが、本ツールは commit / push / リモート設定を行わない。

### 記録フォルダーの見方

```text
reports/audit/
└── sub-<SUBSCRIPTION_ID>/
    └── rg-<resource_group>/
        └── <YYYYMMDD-HHMMSSffffff>Z-run-<実行識別子>/
            ├── snapshot.json    取得した構成（実値を含む）
            ├── result.json      匿名化された比較結果
            ├── issue-draft.md   差分がある場合の未投稿 Issue（実名・実値を含む）
            └── complete.json    比較完了の記録
```

日時は **UTC の取得開始時刻**、`ffffff` はマイクロ秒。同時刻の衝突を避けるため実行識別子も付く。目的の実行フォルダーにある `issue-draft.md` をエディターで開く。GitHub には投稿されない。失敗時は `failed.json`、中断時は途中の記録が残る場合があるが、完了マーカーのない記録は次回の比較基準にならない。

下書きの冒頭で、変更があった対象の件数と差分行数を確認できる。「検出した変更」は Firewall / Firewall Policy ごとのブロックに分かれ、Policy 配下はルール コレクション グループ、コレクション、ルールの順にたどれる。たとえばネットワーク ルールとアプリケーション ルールが同時に変わった場合は、種別と名前を見出しにした別々のブロックに表示する。同じルールの複数項目は一つの前後比較表にまとまる。

過去の `changes_detected` 記録から下書きを新規作成するには、同じスコープの環境変数を設定し、実行識別子を指定する。Azure への接続や比較基準の更新は行わず、既存の下書きは上書きしない。外部保存先では `--external-store '<PRIVATE_EVIDENCE_DIRECTORY>' --confirm-external` を加える。

```powershell
python .\usecases\006-azure-config-change-audit\tools\audit.py --approved --draft-run run-<RUN_IDENTIFIER>
```

旧記録には表示名の大文字・小文字が保持されていないため、下書きには正規化名と「未確認」を表示する。

従来の `scope-…/run-…` 形式の記録がある場合は、対象を上記の環境変数で指定し、通常実行前に次を実行する。Azure に接続せず、対象スコープの実行フォルダーだけを移動し、ファイルの内容と証跡トークンを維持する。失敗や中断があっても再実行でき、既存ファイルは上書きしない。

```powershell
python .\usecases\006-azure-config-change-audit\tools\audit.py --approved --migrate-only
```

外部保存先では上記に `--external-store '<PRIVATE_EVIDENCE_DIRECTORY>' --confirm-external` を加える。Git 追跡中の記録を移動すると Git 上は削除・追加に見えるため、移行前に変更内容と権限を確認する。

## 受け入れ条件

- 対話起動で対象がなければ ID・RG 名を尋ね、両方が指定済みなら再質問しない。どちらの場合も、対象と保存先を確定して承認されるまで Azure 取得を開始しない。利用者による環境変数の事前設定は不要。

- 初回は完全な記録を作成し `no_baseline`、未投稿 Issue は作らない。2 回目に変更がなければ `no_changes`。
- 対象の追加・削除・変更は ARM パスと親子別名を持つ `added` / `removed` / `modified` の行として出力される。配列要素の並び替えだけでは差分にならない。
- 失敗・不完全取得・未知のルール型・不正な記録・矛盾は `indeterminate`。差分や Issue を部分出力せず、失敗した記録は基準にしない。
- 未確認 Portal 項目は未確認のまま、既知の差分だけを未投稿下書きにする。既存画面について根拠・日付・表示言語がある項目だけを確認済みとする。
- この公開リポジトリでは実機証跡が無視され、追跡済みやリンクによる保存先逸脱は拒否される。承認済みの外部保存先では追跡済み基準を使って比較できる。

## 注意事項

- `reports/` のフォルダー名には実際のサブスクリプション ID・RG 名、スナップショットや別名辞書には実環境情報が含まれます。Git ignore はアクセス制御ではなく、強制追加・公開・共有を防ぎません。パスを含む画面・ログも公開しないでください。
- 実運用で Git を証跡に使う場合は、組織の情報分類、非公開リポジトリの権限、暗号化、保存期間、バックアップ、履歴の削除・漏えい対応を別途確認してください。Git の履歴は改ざん防止を保証しません。秘密情報は非公開リポジトリにも保存しないでください。
- ツールは HTTP 挿入ヘッダーや説明文を保存しませんが、構成値中に混入した秘密情報の完全な検出はできません。保存対象の機微性は利用者が事前に確認してください。保存先は同一ディレクトリ内でハードリンクを作成できる必要があります。
- 下書きは実名・設定値を含む機密情報です。一部の明らかな認証情報らしい文字列は伏せますが、秘密情報を完全には検出できません。共有・投稿前に利用者が内容と宛先を確認してください。チャットには匿名化した要約のみを出します。起票は本ユースケースの外で行います。

## 参考

- [構造化差分・ARM 取得契約（仕様版 1）](specification.md)
- [Azure Firewall Policy のルール セット](https://learn.microsoft.com/azure/firewall/policy-rule-sets)
