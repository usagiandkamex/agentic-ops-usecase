# VS Code / GitHub Copilot app 共通の実行環境

対象は **VS Code の Copilot ハーネス**と **GitHub Copilot app** です。VS Code の Local ハーネス、CLI 単独、GitHub 上の cloud agent は対象外です。両クライアントで同じリポジトリのルートを開いてください。プロジェクト設定は共有しますが、認証・信頼・権限・個人設定・実行ホストは自動同期されるとは限りません。

## 共通構成

| 用途 | 配置 | 契約 |
| --- | --- | --- |
| エージェント | `.github/agents/*.agent.md` | `target: github-copilot`、共通ツール別名。ワーカーへの委譲順と出力所有権は本文に従う |
| 入口 14 件 | `.github/skills/<name>/SKILL.md` | `name` とディレクトリ名が一致。従来と同じ `/azure-…` 名で呼び出す |
| 指針 | `.github/copilot-instructions.md`、`.github/instructions/` | 分析時にも対象ユースケースの指針を明示して読み込む |
| MCP | ルート [`.mcp.json`](../.mcp.json) の `mcpServers` | エディター専用の `.vscode/mcp.json` は併用しない |

スキルの読み込みだけではエージェントは自動選択されません。対応エージェントを先に選ぶ方法を推奨します。別エージェントで起動した場合はスキル本文の指定先へ委譲し、見つからなければ代行せず停止します。質問・承認は委譲先の Orchestrator が行い、承認待ちの間にワーカーを起動しません。

| コマンド群 | 対象エージェント |
| --- | --- |
| `/azure-{reliability,security,cost,opex,performance}-analysis` | `azure-resource-analyst` |
| `/azure-{inventory-collection,vulnerability-assessment,patch-assessment}` | `azure-config-inventory-analyst` |
| `/azure-{inbound-access-check,outbound-access-check,network-change-proposal}` | `azure-network-access-analyst` |
| `/azure-availability-report` | `azure-availability-reporter` |
| `/azure-retirement-report` | `azure-retirement-analyst` |
| `/azure-config-change-audit` | `azure-config-change-audit` |

## セットアップ

1. 組織で承認された現行版の VS Code と GitHub Copilot 拡張機能、または GitHub Copilot app を利用し、Copilot を利用できる GitHub アカウントでサインインします。VS Code は新しいチャットの Session Target で **Copilot** を選択します。
2. 実行ホストに **サポート中の Node.js LTS（22 以上）** を用意します。005・006 はサポート中の Python（3.11 以上を推奨）も必要です。リモート実行では、エディターのある PC ではなくエージェント / MCP が実行される側のインストールとネットワークを確認します。
3. ルート `.mcp.json` を確認し、使用するサーバーだけを各クライアントの MCP 管理画面で有効にします。ファイルの存在は起動・認証・承認の完了を意味しません。005 専用のセッションでは Azure MCP を無効にしてください。005 に Azure 認証は不要です。
4. 001〜004・006 の Azure 接続が必要な場合だけ、利用者が明示的に Azure 認証を行います。Reader を基本とし、コスト等の追加照会は必要最小権限とします。CLI 代替には別途 `az` のインストールと対象確認が必要です。006 は Azure CLI の認証を使って固定された ARM GET を実行します。MCP の読み取り専用指定は CLI を制限しません。
5. 新セッションでスキル 14 件と対象エージェントを確認します。VS Code は **Chat: Open Customizations** の Agents / Skills / MCP Servers から、app は対応するカスタマイズ / MCP 管理機能で、リポジトリ由来の定義と実際のツールを確認します。見えない場合はルート・実行ホスト・組織ポリシー・重複した個人定義を調べ、他エージェントで代行しません。
6. 質問には各ホストで利用可能な質問ツールを優先します。VS Code 固有の `vscode/askQuestions` を app で必須にしません。質問ツールがなければ番号付き選択肢で回答を待ち、未回答・キャンセルを承認とみなしません。

### MCP の固定版と公開範囲

| キー | 構成 | 利用目的 |
| --- | --- | --- |
| `azureMcp` | `npx -y @azure/mcp@3.0.0 server start --read-only` | 001〜004 の Azure READ |
| `microsoftReleaseCommunications` | Microsoft 公開 HTTP エンドポイント、Azure Updates の取得 2 ツール | 002 の EOL 補完、005 の本文取得 |
| `microsoftLearn` | Microsoft 公開 HTTP エンドポイント、検索 / ページ取得 | 005 の対応策補完 |

Azure MCP は **npm に実在する安定版 3.0.0** に固定しています。調査時の候補 3.0.3 は npm で取得できず、`latest` はベータ版を指していたため採用していません。3.0.0 の `--read-only` 起動ヘルプと、同じ引数での MCP `initialize` / `tools/list`（67 ツール）を確認しました。既定の namespace モードでは `deploy` 等のルーター名も公開され、すべてに `readOnlyHint` が付くわけではないため、名前や注釈だけで個別コマンドの制限まで検証済みとは扱いません。実 Azure の照会・書き込み試行は行っていません。利用前に実際のツール一覧と承認済みスコープの READ を確認してください。リソース種別非対応・権限不足・取得失敗は正常な健全性や 0 件と扱いません。

MRC / Learn は公開エンドポイントで Azure 認証不要です。サーバー名に空白を使わず、エージェントの `<server>/*` 参照と一致させています。個人 MCP 設定や拡張機能由来で同じサーバーがある場合、重複を利用者が確認して片方を無効にします。サインイン・秘密情報・トークンを共有ファイルへ書かないでください。

### ツール制限の境界

`user-invocable: false` はワーカーを選択メニューから隠す指定であり、アクセス制御ではありません。旧 Local の `agents:` 許可リストも Copilot の制限としては使いません。本文の委譲先・順序は実行契約であり、サンドボックスではありません。

`tools` は共通の `read` / `edit` / `execute` / `search` / `web` / `agent` / `todo` と MCP 名前空間を使います。ただし標準必須ツールの追加やホスト変換があるため、記述だけから「それ以外のツールは絶対に無い」と結論づけません。特に VS Code の変換は `strict-tools-list` 等を転送しないため、それを保証として追加していません。

指針やテンプレート中に残る `read_file` / `create_file` / `replace_string_in_file` は操作の意味を表す表記であり、同名のエディターツールを必須にしません。各ホストの `read` / `edit` が提供する同等操作を使い、初回作成・以降編集・テンプレート逐語保持等の契約はそのまま守ります。`run_in_terminal` は `execute` に対応します。同等操作が利用できない場合は停止し、ファイル操作を端末や新規生成スクリプトで代行しません。006 の記録・比較は個別仕様で許可された同梱ツールを使います。

006 の実機証跡は、この公開リポジトリでは Git 無視対象です。実運用では承認した外部の非公開保存先を利用し、必要に応じて利用者が Git で証跡管理します。ツールは非公開性を保証せず、コミットや push も行いません。詳細は [006 の利用手順](../usecases/006-azure-config-change-audit/README.md)を参照してください。

005 オフラインワーカーは `read` / `edit` **だけ**が有効な環境で使います。端末・Web・MCP・委譲等が有効、または実効ツールを確認できない場合は、本文を処理させず停止し、制限可能なホストで再開します。読み取りパスの限定は本文の指示であり、ファイルサンドボックスではありません。取得済み本文との照合・サニタイズ・独立レビューも維持しますが、それらをツール制限の代替とはしません。

## 受け入れ確認

構成の静的検査と実際のクライアント実行は別です。**この更新時点では両クライアントの UI / 実 Azure による E2E は未検証**です。下記は利用者環境で行う受け入れ手順であり、合格実績の表ではありません。実 Azure を使う場合は非本番・明示承認済みの対象で READ のみ実施します。

| 確認対象 | VS Code / Copilot | GitHub Copilot app | 合格条件 |
| --- | --- | --- | --- |
| 新セッションでの検出 | 未実施 | 未実施 | 14 スキルと 6 入口エージェントが重複なく検出される |
| 実行ホスト・認証・MCP | 未実施 | 未実施 | 意図したホストで対象 3 サーバーが必要時のみ動き、キーとツール参照が一致 |
| 入口と委譲 | 未実施 | 未実施 | 14 件それぞれで入力・事前選択・指定 Orchestrator が保持され、未検出時に代行しない |
| 承認・キャンセル | 未実施 | 未実施 | 承認前はスコープ / 能力判別だけ。キャンセル時は収集・ワーカー起動なし |
| ワーカーと出力所有権 | 未実施 | 未実施 | 001 の選択柱並列、002 の照合並列、003 の収集→評価→描画、005 の wave が各契約どおり |
| 実効ツールの制限 | 未実施 | 未実施 | ワーカーの実際のツールを確認。005 オフラインは read/edit 以外が無く、不明なら停止 |
| 失敗・判定・成果物 | 未実施 | 未実施 | 各ユースケースの匿名化受け入れケースが契約と一致し、テンプレート・リンク・数値・ゲートが整合 |

1. まず匿名化した入力で 14 件のルーティングと承認待ちを確認し、キャンセルします。承認を模擬して実 Azure を無断照会しないでください。
2. 005 オフラインは外部本文を渡す前に実効ツールを確認します。禁止ツールを試す場合も実データや外部送信を使わず、ホストのツール一覧・実行ログで拒否 / 非公開を確認します。
3. 別途承認した READ の実行で、各 usecase のゲートと成果物を確認します。003 の Unknown、004 の欠損と SLA 未判定、002 の列挙失敗を成功に変換しないことも確認します。
4. 記録にはクライアント版・実行ホスト・実効ツール・実施範囲・合否・未実施理由を残します。実 ID・認証情報・実環境のログは公開 PR に添付しないでください。

## 公式仕様

- [Local から Copilot への移行](https://code.visualstudio.com/docs/agents/run/move-to-copilot)
- [Agent Skills（app を含む対応クライアント）](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference)
- [エージェントと変換時の制限](https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference)
- [portable MCP 構成](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)
- [Azure MCP 3.0.0 安定版](https://github.com/microsoft/mcp/releases/tag/Azure.Mcp.Server-3.0.0)
