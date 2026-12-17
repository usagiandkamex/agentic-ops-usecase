# 構成変更監査の仕様版 1

## 対象と取得

単一のサブスクリプションと RG を明示し、Azure CLI の既存認証による ARM GET を使う。CLI の既定サブスクリプションや暗黙ログインは使わない。CLI でアクセストークンを取得し、ツールが HTTPS GET を実行する。URL やトークンを CLI 引数に渡さず、リダイレクトは追跡しない。Azure MCP の汎用 ARM list で本仕様の API 版・ページング・全件確認を同一の契約として実行できることは未確認のため、取得はレビュー済み同梱ツールに統一する。

| 対象 | ARM 型 | GET（`api-version=2026-03-01`） |
| --- | --- | --- |
| Firewall | `Microsoft.Network/azureFirewalls` | `/subscriptions/<SUBSCRIPTION_ID>/resourceGroups/<RESOURCE_GROUP>/providers/Microsoft.Network/azureFirewalls` |
| Firewall Policy | `Microsoft.Network/firewallPolicies` | `/subscriptions/<SUBSCRIPTION_ID>/resourceGroups/<RESOURCE_GROUP>/providers/Microsoft.Network/firewallPolicies` |
| Rule Collection Group | `Microsoft.Network/firewallPolicies/ruleCollectionGroups` | 上記 Policy のパスに `/<POLICY_NAME>/ruleCollectionGroups` を追加 |

同一 RG 内の Policy をすべて列挙し、それぞれの Group を列挙する。Firewall の Policy は参照であり、Firewall 配下の子リソースではない。Group の `properties.ruleCollections[]` と `rules[]` は Group の応答に含まれる。外部 RG の参照先、基底 Policy、IP Group、Classic ルールおよび下記以外のプロパティは対象外であり、対象外に変更がないとは判断しない。

すべてのページが取得でき、ID が指定 RG・期待する親に一致し、Group と Collection の配列、種別、型、識別子に不備がない場合だけ完全な取得とする。`nextLink` は HTTPS の `management.azure.com`・最初の要求と同じパス・固定 API 版に限定し、循環や不一致は拒否する。`provisioningState` が存在して `Succeeded` 以外なら判定不能。エラー本文や ARM 応答は画面に出さない。複数 GET は原子的ではなく、開始・終了時刻を記録する。取得中のすべての同時変更を検出できる保証はない。

同じページの取得は、アクセストークンの取得を含め初回込みで最大 3 回。Azure CLI のトークン取得コマンドがタイムアウトまたは失敗した場合、ARM の通信中断・タイムアウト、HTTP `408` / `429` / `500` / `502` / `503` / `504` の場合は再試行する。待機は通常 1 秒、次に 2 秒。`Retry-After` が秒数で指定されていればそれ以上待つが、60 秒を超える指定には `arm_retry_wait_exceeded` で停止する。ARM の権限拒否や不正な応答・入力、検証失敗は再試行しない。3 回で取得できなければ `azure_auth_retries_exhausted` または `arm_request_retries_exhausted` とし、`indeterminate` で終了する。差分・下書き・新しい比較基準は作らない。

## 比較対象と型

存在するプロパティのみを保持し、欠落を `null` や空リストに変換しない。以下のフィールドにおける明示的 `null`、型不正、未知の `ruleType` は拒否する。未列挙プロパティは比較対象外。`etag`、`provisioningState` 等の状態・揮発値は比較しない。

| 対象 | 保持するプロパティと型 |
| --- | --- |
| Firewall | `properties.firewallPolicy.id`: 文字列 |
| Policy | `properties.threatIntelMode`: 文字列 |
| Group | `properties.priority`: 整数 |
| Collection | `properties.ruleCollections[].priority`: 整数、`.ruleCollectionType`: 文字列、`.action.type`: 文字列 |
| Rule | `properties.ruleCollections[].rules[].ruleType`: `NetworkRule` / `ApplicationRule` / `NatRule` |
| Rule | `.sourceAddresses`, `.sourceIpGroups`, `.sourceKubeSelectorGroups`, `.destinationAddresses`, `.destinationIpGroups`, `.destinationFqdns`, `.destinationPorts`, `.ipProtocols`, `.targetFqdns`, `.targetUrls`, `.fqdnTags`, `.webCategories`, `.sourceGeoLocations`, `.destinationGeoLocations`: 文字列配列 |
| Rule | `.translatedAddress`, `.translatedFqdn`, `.translatedPort`: 文字列、`.terminateTLS`: 真偽値、`.protocols`: `{protocolType: Http / Https, port?: 0〜64000 の整数}` の配列 |

種別別の対応項目は [ARM 型リファレンス](https://learn.microsoft.com/en-us/azure/templates/microsoft.network/2026-03-01/firewallpolicies/rulecollectiongroups) に従う。`NetworkRule` は送信元・宛先のアドレス、IP Group、地域、Kubernetes Selector、FQDN、ポート、IP プロトコル、`NatRule` は送信元・宛先、ポート、IP プロトコル、変換先、`ApplicationRule` は送信元、宛先アドレス、FQDN・URL・タグ・カテゴリ、アプリケーションプロトコル、TLS を対象とする。種別に不適切な対象フィールドや、NAT とフィルターの Collection 型が一致しないルールは拒否する。ルールの説明文と HTTP 挿入ヘッダーは機微な自由記述を含み得るため取得結果への保存・比較対象に含めない。

配列は上記の列挙型・集合型に限り要素を正規順に並べ、重複要素を拒否する。ルールやコレクションは親と名前で照合し、配列の位置を識別子にしない。その他の配列・プロパティにはこの規則を適用しない。大文字小文字を除く ARM ID、親と名前の正規化が同じ対象に重複すれば拒否する。ARM が返す未対象フィールドを勝手に監査済みとして扱わない。

## ローカル記録の契約

`sub-<SUBSCRIPTION_ID>/rg-<RESOURCE_GROUP>/<YYYYMMDD-HHMMSSffffff>Z-run-<ランダム識別子>/` ごとに `snapshot.json`、`result.json`、`complete.json` を保存する。フォルダー名の時刻は取得開始時刻の UTC、末尾は同時刻でも衝突しない識別子。RG 名は小文字に正規化する。パスに実際のサブスクリプション ID と RG 名を含むため、フォルダー名も機密情報として扱う。保存先自体を保護する。API 版または仕様版が異なる記録とは比較しない。

旧 `scope-<ハッシュ>/run-<ランダム識別子>/` は、対象スコープを指定した `--migrate-only` で移行する。スナップショットや差分ファイルを書き換えず実行フォルダーだけを移動し、従来の `run-…` 証跡トークンを保持する。スナップショットがない失敗・未完了記録は実行フォルダーの更新時刻を時刻の代用とする。移行対象が残っていると通常実行は `migration_required` で停止する。移行は同じファイルシステム内で行い、中断時は同じコマンドを再実行できる。旧記録と移行先の内容が衝突した場合は上書きしない。

`snapshot.json` は `version`（整数 1）、`apiVersion`（文字列）、`scopeHash`、ランダムな `scopeAlias`、UTC の `startedAt` / `endedAt`、永続的な `aliases` 辞書、`entities` 配列を持つ。各 entity は `kind`、内部識別用の `identity` と `parent`、上表の `values`、任意の `displayName` を持つ。`displayName` は名前の大小文字を保持するが比較キーには使わず、旧記録では省略可能。その場合は正規化名を使い大小文字未確認と明示する。内部識別子・値・別名辞書には実機情報が含まれるため、公開・チャットへの再掲をしない。管理ファイルを含め不正な型・未知フィールド・重複・親なし・不整合は拒否する。

開始時に同一スコープ・同一契約の完了済み記録のうち、取得終了時刻が最新のものを基準とする。取得後、スナップショット、比較結果、差分があればローカル下書き、最後に完了マーカーの順に保存する。マーカーがない途中記録は基準にならない。過去の確定済みスナップショットは上書きしない。同時実行のロックが残った場合は原因を確認し、実行中でないと判断できるまで手動削除しない。

| 状態 | 条件 | 出力 |
| --- | --- | --- |
| `no_baseline` | 完全な取得に成功し、互換性のある完了済み記録がない | 記録のみ、下書きなし |
| `no_changes` | 完全な取得と比較に成功し、対象フィールドの差分がない | 期間と状態のみ |
| `changes_detected` | 完全な取得と比較に成功し、1 行以上の差分がある | 未投稿 Issue 下書き |
| `indeterminate` | 認証・取得・記録・整合性等の失敗 | エラーコードのみ、差分や下書きなし |

## 構造化差分と出力

成功時の JSON は `version`, `status`, `comparison: {baseline, current}`, `changes` を持つ。時刻は UTC、初回の `baseline` は `null`。`changes_detected` 以外の `changes` は空。各行は次の属性だけで構成し、前後の実値は含めない。

| 属性 | 意味 |
| --- | --- |
| `alias` | ランダムなスコープ別名と、親から子への永続的な連番別名 |
| `resourceType` | `firewall` / `policy` / `group` / `collection` / `rule` |
| `changeType` | `added` / `removed` / `modified`。前後の有無と一致 |
| `armPath` | `properties.ruleCollections[].rules[].destinationPorts` のような ARM パス。`[]` は配列の位置ではなく別名で対象を特定する |
| `changeKey` | `alias`・種別・ARM パス・変更種別を `|` で連結。同一記録系列内で安定し、前後値・実 ARM ID・取得時刻を含まない |
| `evidence` | `{baseline, current}`。各値は実行フォルダー名の末尾に含まれる `run-…` トークンまたは `null` であり、実ファイルパス・URL・実値を含まない |

追加は current、削除は baseline、変更は両方の証跡を持つ。対象自体の追加・削除では、その対象に存在する比較対象フィールドごとに行を作り、対象フィールドが空なら対象パス自体を行にする。配列全体の変更は当該プロパティの 1 行とする。変更キー重複や状態と行の矛盾は拒否し、部分結果を出さない。

`issue-draft.md` はローカルの機密情報であり、比較期間、対象の親子関係と実名、変更種別、前後値、ARM パス、変更キーおよび証跡トークンを含む。対象が存在しないこととプロパティがないことを区別する。明らかな認証情報やクエリ付き URL は伏せるが、秘密情報を完全には検出できない。変更済みの事実を再実施する指示にせず、意図と影響の確認を促す。画面未確認の場合はその旨を明示する。未信頼の値は Markdown と HTML として解釈されないようエスケープする。チャットには実値を出さない。

下書きは変更対象の件数と差分行数を区別して表示する。差分を階層別名でまとめ、Firewall / Firewall Policy → ルール コレクション グループ → コレクション → ルールの順に見出しを付ける。同じ親の見出しは繰り返さず、設定が変わっていない親は見出しのみとする。ルールの見出しには ARM の `ruleType` に基づく種別と名前を表示する。変更対象ごとに前後比較表を一つ出力し、すべての差分行を保持する。この整形は構造化差分 JSON を変更しない。

完了済みの変更記録を `--draft-run` で再処理する場合、同一スコープ内の完了済み比較元を一意に解決し、両スナップショットの再比較と保存済み結果の完全一致を確認する。不一致・欠損・曖昧さは停止し、既存下書きは上書きしない。Azure にはアクセスしない。

CLI 失敗時は終了コード 1 と `{"version":1,"status":"indeterminate","error":"<ERROR_CODE>"}` のみを返す。成功時は終了コード 0 と上記 JSON を返す。生の構成値、ARM 応答、CLI のエラー本文は標準出力に出ない。

## Portal の対応付け

公式文書または実際の**既存**リソース画面の明記に基づく場合のみ、対象型と ARM パスから画面の項目・経路を転記し、確認日・表示言語・出典を添える。作成画面の手順から既存画面を推測しない。証拠不足は「未確認」、確認済みで編集できないものは「編集不可」、画面に存在しないことを確認したものは「ARM のみ」と区別する。未確認を ARM のみと断定しない。差分がある場合でも Portal の根拠不足は差分の不存在を意味しない。

## 参考

- [Azure Firewalls - List](https://learn.microsoft.com/en-us/rest/api/firewall/azure-firewalls/list?view=rest-firewall-2026-03-01)
- [Firewall Policies - List](https://learn.microsoft.com/en-us/rest/api/firewall/firewall-policies/list?view=rest-firewall-2026-03-01)
- [Firewall Policy Rule Collection Groups - List](https://learn.microsoft.com/en-us/rest/api/firewall/firewall-policy-rule-collection-groups/list?view=rest-firewall-2026-03-01)
