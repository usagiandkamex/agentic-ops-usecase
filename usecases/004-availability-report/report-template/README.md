# レポートテンプレート（ユースケース 004 定期稼働報告）

**`azure-availability-reporter`（エージェント）** はレポート生成時、このフォルダのテンプレートを **`read_file` で読み込み**、`findings.json` の実データで
`{{TOKEN}}` を置換し `<!-- BEGIN X -->`〜`<!-- END X -->` 区域を実データ件数だけ複製した **完成ファイルを `create_file` で** `reports/<YYYYMMDD-HHmmss>/` に書き出します。
**`Copy-Item` 等のシェルコピーや外部スクリプト実行で作らない**（トークンが未置換のまま残る）。

## 入力ファイル（SLA / 稼働率目標・必須ではないが目標列を出すなら必須）

- **[sla-targets.csv](sla-targets.csv)** — 対象システムの **SLA / 稼働率目標（非機能要求グレードで定義した「構築中システム自身」の目標値）** の入力。**Azure サービスの公表 SLA ではない**。
  - 列: `scope`(system|resourceType|resourceName) / `identifier`(system=\*・resourceType=種別文字列・resourceName=リソース名) / `availabilityTargetPct`(目標稼働率%) / `rtoMinutes`(任意) / `rpoMinutes`(任意) / `note`。`#` 行はコメント。
  - 優先順位: resourceName > resourceType > system。
  - エージェントはこれを `read_file` で読み、`findings.json` の `availability[].slaTarget` / `slaTargetSource` / `rtoTargetMinutes` / `rpoTargetMinutes` の入力元にする。
  - **未入力（該当行なし）のリソースは、目標列を「未入力（要指定）」と表示し達成判定をしない**（Azure 公表 SLA で代替しない）。`findings.json` の `metadata.slaTargetsInput.provided` で入力有無を記録する。
  - このファイルは入力テンプレート。実値を埋めたものはローカル（reports 配下等）で扱い、リポジトリには実値をコミットしない（プレースホルダ使用）。

> **フォルダ名 `<YYYYMMDD-HHmmss>`**: **JST（UTC+9）基準**の実際の実行時刻（秒精度）で命名し、各実行を区別する。
> 取得例（PowerShell）: `[DateTime]::UtcNow.AddHours(9).ToString('yyyyMMdd-HHmmss')`。

## 出力ファイル（3 種類の成果物＋進捗ファイル）

1. **HTML（人が読む・マルチページ・4 ページ）** — `report-template/*.html` を `read_file` で読み、トークン置換と BEGIN/END 行複製で完成させ `create_file` で生成:
   - [index.html](index.html) — 概要（メタ・対象期間・収集能力・総合可用性ゲージ・サマリカード・総評・主なインシデント/アラート抜粋・各ページへのタブリンク）
   - [availability.html](availability.html) — リソース別 稼働率 / SLA 達成状況 ＋ 種別別 SLA サマリ
   - [incidents.html](incidents.html) — 期間内インシデント（Resource Health / Service Health）＋ 発火アラート
   - [operations.html](operations.html) — 運用点検チェックリスト（監視カバレッジ / バックアップ設定 / 冗長構成）＋ 非機能要求グレード 項目マッピング
2. **CSV（機械可読データ）** — ヘッダはそのまま `{{*_ROWS}}` を全データ行に置換して生成（UTF-8 BOM 付き）:
   - [availability.csv](availability.csv) — リソースごとに 1 行。`resourceId,resourceName,resourceType,period,requestedStart,requestedEnd,availabilityPct,evidenceStatus,denominatorMinutes,downtimeMinutes,observedAvailabilityPct,observedDenominatorMinutes,observedDowntimeMinutes,observedIntervals,currentState,currentStateAt,slaTarget,slaTargetSource,rtoTargetMinutes,rpoTargetMinutes,slaEvaluation,slaMet,slaReason,coverageIds,sourceCoverage,method,source,note`。`sourceCoverage` は当該リソースの全 coverage オブジェクトを JSON 配列として格納する（0 件のイベント/取得不可でも収集範囲が残る）。配列列は JSON 文字列を RFC 4180 で引用、数値/真偽値の null は空欄。
   - [incidents.csv](incidents.csv) — `timestamp,resourceId,resourceName,resourceType,type,severity,title,durationMinutes,status,source,coverageIds`。`incidents[]` のみを出力（alerts は HTML/findings に出力）、不明な継続時間は空欄。証跡 ID は availability.csv の sourceCoverage / findings と照合する。
3. **[findings.json](findings.json)** — 中間データ（単一のデータ源）。HTML/CSV はこの実データで生成する。
   - `metadata`（period=対象期間 / scope / tenantId / subscription / resourceGroup / collectionMethod / capabilities）
   - `summary`（totalResources / overallAvailabilityPct / fullPeriodResourceCount / availabilityNotEvaluatedCount / slaMetCount / slaBreachedCount / slaNotEvaluatedCount / incidentCount / alertCount / unresolvedAlertCount / observedIncidentCount / observedAlertCount / observedUnresolvedAlertCount / incidentCoverageStatus / alertCoverageStatus / monitoringCoveragePct / statusHighlight）
   - `inventory[]`（対象 RG のリソース）/ `availability[]`（リソース別稼働率）/ `incidents[]`（期間内インシデント）/ `alerts[]`（発火アラート）
   - `operationsChecklist[]`（運用点検）/ `slaSummary.byType[]`（種別別 SLA）/ `nfrGradeMapping[]`（非機能要求グレード紐付け）
   - `sourceCoverage[]`（全対象リソース×全収集ソースの要求/実観測区間・取得時刻・欠落・完全性根拠。下記契約）
   - `collectionPlan[]`（capability から導出した収集タスク契約。`task` / `requiredBy` / `dueStep`（3/4） / `status`（`pending`→`done`/`empty-verified`/`downgraded`/`failed`） / `evidence`（`query` / `resultCount` / `collectedAt` / `note`＝coverage ID と理由））。G0 はタスク登録、G1 は dueStep=3、G2 は dueStep≤4、G3 は全タスクの terminal 化を確認。`done` は非空結果と完全取得証跡、`empty-verified` は全対象・当該ソースの全要求区間の検証済み 0 件限定。部分/未取得は `downgraded` とし証跡と欠落を残す。中間データで HTML/CSV には出力しない。
4. **[progress.md](progress.md)** — 実行中の**進捗トラッキング**（ワークフロー遵守の強制）。**起動直後（手順 1 のスコープ確認より前）**に `read_file` で読み `create_file` で作成し（保存先フォルダもここで確定）、各手順の切れ目で `replace_string_in_file` により更新・自己検査してから次工程へ進む。`reports/` 配下のローカル成果物（コミットしない）。

## トークン一覧（各テンプレ先頭コメントが正）

- 共通メタ: `META_DATETIME`(JST) / `PERIOD_LABEL` / `PERIOD_START` / `PERIOD_END` / `META_SCOPE` / `TENANT_ID` / `SUBSCRIPTION_NAME` / `SUBSCRIPTION_ID` / `RESOURCE_GROUP` / `COLLECTION_METHOD`
- 収集能力(index): `CAP_RESOURCE_HEALTH` / `CAP_METRICS` / `CAP_ACTIVITY_LOG` / `CAP_ALERTS` / `CAP_BACKUP`
- 総合(index): `OVERALL_VAL` / `OVERALL_UNIT` / `OVERALL_GAUGE_VALUE` / `OVERALL_COL`(=var(--good|warn|bad)) / `OVERALL_PILL_CLASS`(good|warn|bad) / `OVERALL_LABEL` / `STATUS_HIGHLIGHT`。数値は値に単位を含めず、単位トークンを `%` とする（0/100 も同様）。null は値「—」・単位は空文字・描画専用値 0・warn・「未評価（証拠不足）」にし、「—%」や実測0%と区別する。
- サマリカード(index): `TOTAL_RESOURCES` / `FULL_PERIOD_RESOURCES` / `SLA_MET` / `SLA_BREACHED` / `SLA_NOT_EVALUATED` / `INCIDENT_COUNT` / `UNRESOLVED_ALERTS` / `MONITORING_COVERAGE`。`COVERAGE_SUMMARY` に全期間/観測範囲限定の各件数・範囲・欠落を明示する。
- 区域: `TOP_INCIDENT_ROWS`(index) / `AVAILABILITY_ROWS`・`SLA_TYPE_ROWS`・`COVERAGE_ROWS`(availability) / `INCIDENT_ROWS`・`ALERT_ROWS`(incidents) / `OPS_CHECKLIST_ROWS`・`NFR_MAPPING_ROWS`(operations)
  - `AVAILABILITY_ROWS`: `RESOURCE_NAME/RESOURCE_TYPE` は当該行、`AVAILABILITY_PCT/EVIDENCE_STATUS/DENOMINATOR_MIN/DOWNTIME_MIN` は全期間欄、`OBSERVED_AVAILABILITY/OBSERVED_INTERVALS/OBSERVED_DENOMINATOR_MIN/OBSERVED_DOWNTIME_MIN` は observed* 欄、`CURRENT_STATE_NOTE` は現在状態＋取得時刻。`SLA_TARGET/RTO_TARGET/RPO_TARGET` は入力目標、`SLA_MET_LABEL/SLA_MET_CLASS/SLA_REASON` は判定/理由、`METHOD_NOTE` は method/source/note、`COVERAGE_IDS` は参照 ID。未評価は warn・「未評価」、数値 null は「—（証拠不足）」、目標未入力は「未入力（要指定）」。
  - `SLA_TYPE_ROWS`: `RESOURCE_TYPE/SLA_TARGET/AVG_AVAILABILITY/MET_COUNT/BREACHED_COUNT/NOT_EVALUATED_COUNT` は byType の対応欄。目標混在は「混在」、未入力は「未入力（要指定）」。
  - `COVERAGE_ROWS`: `COVERAGE_ID/RESOURCE_NAME/SOURCE/COVERAGE_PURPOSE/REQUESTED_INTERVAL/COVERAGE_OBSERVED_INTERVALS/RETRIEVED_AT/RETRIEVAL_STATUS/COVERAGE_STATUS/RESULT_COUNT/GAPS_REASONS/COMPLETENESS_EVIDENCE` は sourceCoverage の id/対象名/source/purpose/要求区間/observedIntervals/retrievedAt/retrievalStatus/status/resultCount/gaps/query＋completenessEvidence＋limitations。全行を表示する。
  - incidents の `INCIDENT_COVERAGE_NOTE/ALERT_COVERAGE_NOTE` はソース別の全期間/観測件数・実区間・欠落・取得時状態の説明。各イベント行の `COVERAGE_IDS` は参照 ID。

## 証拠・収集範囲・集計のデータ契約

1. **区間と完全性**: 期間はオフセット付き ISO 8601 の半開区間 `[start,end)`（月末翌日 00:00 が終了）。`observedIntervals` と `gaps` の要素は `start/end`（gaps は `reason` も必須）。区間は要求内にクリップ、重複統合する。イベントの最古/最新時刻を収集範囲に代用しない。`retrievedAt` は取得/試行時刻、未試行は評価記録時刻を用い `notAttempted` とする。
2. **sourceCoverage はソースの取得範囲**: 全対象×各ソース（Resource Health 現在状態/メトリック/Activity Log/アラート、追加した履歴元ごと）に一意な `id/resourceId/source/purpose`、要求区間、実観測区間、取得時刻、`retrievalStatus=succeeded/failed/notAttempted`、`status=full/partial/unavailable`、`resultCount/query/completenessEvidence/gaps/limitations` を記録。未対応・権限不足も省略しない。取得不能/未試行の resultCount は null、成功した空照会は 0 でも completeness 不明なら full ではない。snapshot の履歴観測区間は空・unavailable・全期間ギャップとし、現在値は availability 行の currentState/currentStateAt へ置く。
3. **full の証拠**: ソース目的は `currentState/availability/incidents/alerts`。full はその目的の全要求区間を、記録開始/保持・全ページ取得・権限/対象対応・欠測・境界の裏付けとともに取得できた場合のみ（gaps は空）。partial は証明できる一部区間あり（残りに理由付き gaps）、unavailable は証明可能区間なし（全期間が gaps）。API 成功・期間指定・保持内というだけでは full にしない。アラート通常 30 日、Activity Log 標準 90 日保持は上限の目安であり、前月でも欠け得る。補完は既設・承認済みスコープ・参照権限のある履歴のみ、収集設定は有効化/変更しない。
4. **availability.evidenceStatus は時間可用性証拠**: ソース取得 full と独立。Resource Health スナップショットや、全遷移が記録されない Activity Log の full/0 件のみでは unavailable。開始状態・復旧/終了・サンプル連続性・閾値/単位等が説明できる時間証拠が必要。要求成功率/接続数を時間稼働率に代用しない。Degraded の停止扱いは方法で定義する。
5. **稼働率**: `full` の場合のみ `denominatorMinutes=要求全区間の実経過分`（>0）、`downtimeMinutes=証明された停止区間和集合の分`（0〜分母）、`availabilityPct=100×(1−停止/分母)`。`partial` は全期間のこれら 3 数値を null、別欄 `observedIntervals/observedDenominatorMinutes/observedDowntimeMinutes/observedAvailabilityPct` に十分な部分区間と同式の観測限定値。full 時も observed* を実観測区間で保持可。`unavailable` は全期間/観測数値とも null、観測区間は空。欠測を正常や停止に補完しない。`coverageIds` は根拠行へ解決すること。
6. **SLA**: 有効な入力目標（0〜100）があり、全期間可用性証拠 full かつ数値が有効な場合のみ `slaEvaluation=evaluated` / `slaMet=(availabilityPct>=slaTarget)`。それ以外は `notEvaluated/null` と `slaReason`。入力目標は証拠不足でも保持する。部分値で判定せず、未入力を Azure 公表 SLA で補わない。
7. **集計式**: `totalResources=inventory.length=availability.length`（resourceId 一意）。全対象が full で対象数 > 0 の場合だけ overallAvailabilityPct は全期間値の算術平均、他は null。`fullPeriodResourceCount + availabilityNotEvaluatedCount = totalResources`。`slaMetCount + slaBreachedCount + slaNotEvaluatedCount = totalResources`、前 2 件数は evaluated の true/false のみ。種別別平均もその種別全対象が full かつ非空の場合だけ数値。目標混在は slaTarget=null（表示「混在」）。
8. **件数と 0/不明**: 重複ソースのイベントを ID 等で除外し、`observedIncidentCount/observedAlertCount` は取得範囲限定の実件数、該当ソース取得なしは null。完全性不明の空照会は raw resultCount=0 でも全期間/観測件数を null とし、検証済み0件にしない。`observedUnresolvedAlertCount` は取得した対象期間発火分の New/Acknowledged の取得時件数（期間末の状態ではない）。`incidentCoverageStatus/alertCoverageStatus` は全対象の同目的ソース群の被覆区間和集合で決める（不可の別ソースがあっても検証済み補完元で全区間を覆えば full）。全対象 full の場合のみ `incidentCount/alertCount/unresolvedAlertCount` を数値、他は null。全 Activity Log 取得でも件数は同ソース内記録に限り、0 件は停止なしを意味しない。補完元ごとの coverage 行を残す。
9. **設定率と表示**: monitoringCoveragePct は全対象の現在設定を確認でき対象数 > 0 の場合のみ `100×診断設定あり数/対象数`、他は null。設定ありは過去記録の証拠ではない。null を 0/100 や良好へ変換しない。HTML は「—（証拠不足）」、CSV null は空欄。全期間値と部分値を並べ、部分件数の範囲を明記する。

## セクションの並び順

概要（index）→ 稼働率 / 可用性（availability）→ インシデント / アラート（incidents）→ 運用点検（operations）。タブは 4 ページ共通で同順。

## 空セクションの扱い（該当なし / 確認不可・重要）

- **テンプレートのセクション（`<h2>`・テーブル）は 0 件でも削除しない**。`<tbody>` を空のまま残さず、各テンプレ先頭コメントに記載の
  フォールバック行 `<tr><td colspan="<列数>" class="empty">該当なし…</td></tr>` を **1 行だけ**出力してセクションを残す。
- **必須 SECTION アンカー（`<h2>` 削除の機械検知）**: 各 HTML の各 `<h2>` 直前に安定アンカー `<!-- SECTION: x -->` がある。生成時に**削除・改名せず出力に残す**（消してよいのは先頭コメントブロックのみ）。必須アンカー: index=`summary`/`top-incidents`、availability=`availability-method`/`availability-detail`/`sla-summary`/`source-coverage`、incidents=`incidents-list`/`alerts-list`、operations=`ops-checklist`/`nfr-mapping`。
- **0 件と不明を区別**: 全対象・当該ソースの全要求区間を検証済みなら「当該ソースの対象期間内記録 0 件」、部分なら「観測範囲で 0 件・残期間不明」、未取得なら「確認不可（理由）」。いずれも停止なしとしない。
- **フォールバック行は HTML 限定**。CSV の対象データ 0 件ならヘッダのみ、incidents/alerts も空配列（合成イベントなし）。ただし inventory の対象があれば availability/coverage は未評価/不可でも行を持つ。index の件数 null は「—」、検証済み 0 のみ `0`。

## 生成手順（読み込み → 置換 → 検証）

> **ファイル生成の機構（`create_file` の制約対処・重要）**: テンプレは `read_file` の**参照元**で保存先に複製しない。置換・行複製で**完成形にしてから** `create_file` で **1 回だけ**書き出す。既存ファイルの更新は編集ツール `replace_string_in_file` を使う（`create_file` は新規専用・同一パスへ 2 回目の `create_file` はしない）。大量行は骨組み＋`<tbody>` 内の一意センチネル（例 `<!-- ROWS_HERE -->`）→ `replace_string_in_file` で行置換。**生成スクリプト（`.ps1`/`.py` 等）は書かない・実行しない**。

1. `findings.json` テンプレを読み、`{{TOKEN}}` を実値に置換、各配列を実データ数だけ複製して `create_file` で書き出す。
2. 各 HTML テンプレを読み、`{{TOKEN}}` を置換、`<!-- BEGIN X -->`〜`<!-- END X -->` 区域は**内部の 1 行を実データ件数分複製**して書き出す。**0 件でも `<h2>`・テーブルを削除しない／`<tbody>` を空にしない**（フォールバック行を 1 行）。先頭コメントを削除する。
3. 各 CSV テンプレを読み、ヘッダはそのまま `{{*_ROWS}}` を全データ行に置換する（**カンマ/改行/二重引用符を含む値は RFC 4180 で二重引用符囲み**）。
4. CSV を UTF-8 BOM 付きで再保存する（下記「文字コード」）。
5. **検証（必須・全合格まで確定しない）**: 下記「生成後チェック」を端末の READ コマンドで実行し、不合格なら当該ファイルを再生成して再検証する。

出力に `{{...}}` や `<!-- BEGIN/END -->` マーカー、テンプレート先頭コメントを残さないこと。

## 文字コード（CSV の文字化け対策）

- `create_file` は UTF-8 BOM なしで書き出す。Windows 版 Excel は BOM なし UTF-8 を Shift-JIS と誤認し日本語が化ける。
- 対策: CSV は UTF-8 (BOM 付き) で保存する。書き出し後に PowerShell:
  `$p="<CSVファイルのパス>"; $raw=Get-Content -Raw -Encoding utf8 $p; Set-Content -Path $p -Value $raw -Encoding utf8BOM -NoNewline`
  先頭 3 バイトが 239,187,191 になれば OK。`findings.json` / HTML / `progress.md` は BOM 不要。

## 生成後チェック（例・端末の READ コマンド）

- 残置トークン 0 件: `Select-String -Path $d\*.html -Pattern '{{|<!-- BEGIN|<!-- END'`（0 件）
- SECTION アンカー残存: 各 HTML に必須アンカーが全て存在（不足 0 件）
- `<footer>` と `class="crumb"` と `<style>` が各 HTML に存在（削除・簡略化していない）
- CSV BOM: 先頭 3 バイトが 239,187,191
- 成果物が HTML4/CSV2/findings.json/progress.md のみ（temp-*/別名 findings-*.json なし）
- coverage 全対象×全ソース・区間/gaps・理由・実取得時刻・完全性根拠・coverage ID 参照に欠落なし
- partial/unavailable の全期間数値 null、SLA notEvaluated/null、snapshot から期間稼働率へ変換なし
- 全期間/観測値の区間・分母・停止和集合と計算式、集計の未評価数/件数範囲が上記契約どおり
- CSV ヘッダ列数/順序・JSON 配列列の引用・空欄、HTML の全期間/部分表示・0/不明が findings と一致

## 匿名の受入シナリオ（ライブ Azure 不要）

以下は匿名の契約検証用。日時・件数は仮定であり実環境情報ではない。

| シナリオ | 入力証拠 | 必須結果 |
| --- | --- | --- |
| 保持切れ | 要求区間がアラート30日/Activity Log90日保持外、既設補完元なし | 各 sourceCoverage は unavailable、全期間を理由付き gaps、未取得件数 null。稼働率 null、SLA notEvaluated/null。「記録なし＝停止なし」は不可 |
| 完全な時間証拠 | 1リソース、要求60分すべての時間可用性証拠あり、重複除外後停止6分、入力目標95% | evidenceStatus full、分母60/停止6/全期間90%、SLA evaluated/false、全対象平均90%、未達1 |
| 前月の部分取得 | 要求30日、保持と取得結果の検証で末尾20日のアラートのみ完全、先頭10日は欠落 | ソース partial、実観測20日と欠落10日/理由、観測件数のみ数値、全期間 alertCount/unresolvedAlertCount null |
| 取得不可 | 権限不足または失敗で未取得 | retrievalStatus failed（未試行なら notAttempted）、status unavailable、resultCount null、理由と時刻を残す。HTML「確認不可」、CSV 数値は空欄。0件/100%へ補完しない |
| アラート全取得0件 | 要求全区間のアラート完全取得を検証し0件、Activity Logも完全取得0件、現在状態 Available のみ | 各イベントソース full/0、件数は「同ソース内記録0件」。availability は unavailable/null、SLA notEvaluated/null。現在状態を期間100%へ変換しない |
| 部分時間証拠 | 要求120分、うち60分のみ十分な時間証拠・停止0分、入力目標99% | evidenceStatus partial、全期間値/分母/停止 null、observed 分母60/停止0/100%。SLA notEvaluated/null、総合は null。「部分100%＝全期間達成」は不可 |
| 混在集計 | 2リソースの一方は full/100%、他方は unavailable、両者目標あり | 総合 null、全期間評価可能1/未評価1、SLA達成1/未達0/未評価1。種別内も全件fullでない限り平均 null |
