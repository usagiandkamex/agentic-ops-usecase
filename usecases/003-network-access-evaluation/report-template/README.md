# レポートテンプレート（ユースケース 003）

**`azure-network-report-writer`（レポート生成サブエージェント）** はレポート生成時、このフォルダのテンプレートを **`read_file` で読み込み**、`findings.json` の実データで
`{{TOKEN}}` を置換した **完成ファイルを `create_file` で** `reports/<YYYYMMDD-HHmmss>/` に書き出します。
**`Copy-Item` 等のシェルコピーや外部スクリプト実行で作らない**（トークンが未置換のまま残る）。

> **フォルダ名 `<YYYYMMDD-HHmmss>`**: **JST（UTC+9）基準**の実際の実行時刻（秒精度）で命名し、各実行を区別する。
> 取得例（PowerShell）: `[DateTime]::UtcNow.AddHours(9).ToString('yyyyMMdd-HHmmss')`。

## 出力ファイル（3 種類の成果物＋進捗ファイル）

1. **HTML（人が読む・マルチページ）** — `report-template/*.html` を `read_file` で読み、トークン置換と BEGIN/END 行複製で完成させ `create_file` で生成:
   - [index.html](index.html) — 概要（メタ・評価対象クエリ・総合判定バッジ・サマリ件数・経路レイヤ別の判定・主な変更提案の抜粋・各ページへのタブリンク）
   - [evaluation.html](evaluation.html) — 経路評価（レイヤ別の適用可否・判定・一致規則、および評価した規則の明細）
   - [proposal.html](proposal.html) — 変更提案（期待状態とのギャップ、担当レイヤ別の「何を判断すべきか」チェックリストと変更案（az / Bicep）。**提案のみ・実行しない**）
   - [architecture.html](architecture.html) — 経路図（送信元 → 対象の Allow/Deny と Unknown の経路候補を表示。Unknown は「確認不可・経路候補」と明示し、実際の通過を断定しない。非適用確認済み NA のみ not-on-path に理由付きで列挙）
2. **CSV（機械可読データ）** — `{{RULE_ROWS}}` を全データ行に置換して生成（UTF-8 BOM 付き）:
   - [evaluated-rules.csv](evaluated-rules.csv) — 評価した全規則の明細（レイヤ・規則名・優先度・方向・アクション・プロトコル・送信元/宛先・ポート範囲・一致・レイヤ判定）
3. **[findings.json](findings.json)** — 中間データ（単一のデータ源）。HTML/CSV はこの実データで生成する。
   - `target` / `pathLayers[].rulesEvaluated` は **collector** が確定（READ 収集・判定はしない）。
   - `pathLayers[].matched` / `pathLayers[].decision` / `overall` / `gap` / `proposals` / `summary` は **evaluator** が確定（決定論の可否判定・ギャップ・提案）。
   - `consistencyChecks[]` は宣言（capabilityDetection）と実収集・判定の照合記録（HTML/CSV には出力しない中間データ・0 件でも配列は残す）。
4. **[progress.md](progress.md)** — 実行中の**進捗トラッキング**（ワークフロー遵守の強制）。**オーケストレーター（`azure-network-access-analyst`）が起動直後（手順 2 の入力確認より前）**に `read_file` で読み `create_file` で作成し（保存先フォルダもここで確定）、**各手順の切れ目（手順 1〜7・ゲート G0〜G3）で `replace_string_in_file` により更新・自己検査**してから次工程へ進む（オーケストレーターが手順 1〜3、`azure-network-path-collector` が手順 4・ゲート G0〜G1、`azure-network-access-evaluator` が手順 5・ゲート G2、`azure-network-report-writer` が手順 6〜7・ゲート G3 を更新）。`reports/` 配下のローカル成果物（コミットしない）。

## セクションの並び順（重要）

概要（index）→ **経路評価**（evaluation）→ **変更提案**（proposal）→ **経路図**（architecture）。

## 空セクションの扱い（該当なし / 確認不可・重要）

- **テンプレートのセクション（`<h2>`・テーブル・提案ブロック）は 0 件でも削除しない**。`<tbody>` を空のまま残さず、各テンプレ先頭コメントに記載の
  フォールバック行を **1 回だけ**出力してセクションを残す。
- **「該当なし」と「確認不可」を区別する**: 規則を READ 取得して実際に 0 件のときのみ「該当なし」。参照不可で判定・収集できない場合は「確認不可（<制御> を READ 取得できませんでした）」と明示する（`capabilityDetection` と矛盾させない）。
- **必須 SECTION アンカー**: index=`query`/`verdict`/`path-summary`/`top-proposal`、evaluation=`layer-summary`/`rule-detail`、proposal=`gap`/`proposals`、architecture=`path-diagram`/`not-on-path`。生成時に削除・改名せず出力に残す（消してよいのは先頭コメントブロックのみ）。欠落＝`<h2>` セクション削除として検証ゲートで不合格。
- **本ルールは HTML 限定**。CSV は 0 件ならヘッダ行のみ（合成レコードを追加しない）。`findings.json` の配列も空配列のままにする。index のサマリカード（件数）は 0 でも数値 `0` を表示する。

## 判定モデル（決定論・evaluator が適用）

- 制御別に入力・適用条件・既定動作を評価する（NSG は priority 昇順＋既定規則、App Service は main/SCM 別の規則・明示 default、APIM は要求に適用する実効 inbound ポリシー）。すべてを最初一致や固定スコープ順へ一律変換しない。
- レイヤ enum は `Allow`（許可）/`Deny`（拒否）/`Unknown`（判定不可）/`NA`（対象外）。`applicable=false` / `evidenceStatus=NotApplicable` / NA は**証跡で非適用確認済み**の場合だけ。取得不可・不完全・経路/適用条件未解決は `applicable=true` / `evidenceStatus=Unavailable` / Unknown（matched=null）。NA と Unknown は交換不可。
- **総合 enum は `Allowed`/`Denied`/`Unknown`**。要求通信が必ず通る経路上の**確定 Deny**があれば他が Unknown でも Denied（order 順で最初の拒否を matchedLayer）。経路未解決でその制御を通る保証がなければ、そのレイヤ自体 Unknown とし拒否証拠に使わない。確定 Deny がなく未知・`pathResolved=false`・applicable 0 件（全 NA/空経路含む）なら Unknown。`pathResolved=true` かつ必要な全 applicable レイヤが証跡付き Allow で 1 件以上の場合のみ Allowed。Denied 以外の matchedLayer は null。
- 不足が拒否証明に影響しない場合（必須経路の NSG の先行規則から一致 Deny まで確認済みで、未取得は後続のみ等）は確定 Deny を維持する。適用・先行順序・条件に影響する不足は Unknown。APIM の要求/実効ポリシー未解決から拒否を推測しない。
- **ポート未指定**（`query.port=null`）のときは全ポート前提で評価し、レポートに「全ポート前提」と注記する。
- **desiredState** が `Allow`/`Deny` で現状（overall）と異なる場合のみ `gap.meets=false` とし、担当レイヤ別に `proposals[]`（考慮事項チェックリスト＋az/Bicep）を生成する。**AND の非対称性**: 許可したい（現状 Denied）は**全 Deny レイヤ**を変えないと通らないので `responsibleLayers`＝全 Deny レイヤ・提案は全 Deny レイヤを網羅（1 レイヤだけにしない）。拒否したい（現状 Allowed）はいずれか 1 レイヤで塞げるので最小変更の 1 レイヤ提案で可。`CheckOnly` または期待を満たす場合は提案なし（フォールバック表示）。
- **総合 Unknown は上記の不一致とは区別**: CheckOnly 以外は `gap.meets=null` / `summary.meetsDesired=null` / `responsibleLayers=[]` / `proposals=[]`。CheckOnly は true（評価依頼の完了のみ）。Denied＋Unknown の許可提案は既知の全 Deny を対象とするが、未知の解消・再評価なしに Allowed を保証しない。
- 提案は **最小権限**（送信元は最小範囲＝単一 IP / 最小 CIDR、ポート・プロトコルは限定、可能なら Service Tag / FQDN / プライベートエンドポイントで代替）を原則とする。az / Bicep は**コピー用の提案であり実行しない**。

### findings.json 1.1 の収集契約

- `pathResolved` は必要レイヤ・要求経路が解決済みの場合のみ true。公開経路不存在の確認には `target.publicExposure.verified=true` が必要。未取得の公開状況フラグは null とし、初期 false から「経路なし」を導かない。Private Endpoint や Internal APIM だけで代替公開経路なしと推定しない。
- `pathLayers[].evidenceStatus` は `Complete`（必要証跡取得済み）/`Unavailable`（不足・不完全）/`NotApplicable`（非適用確認済み）。`reason`/`source` に不足・非適用の理由と証跡を記録。規則 0 件でも既定動作があるため、空配列だけで Allow/Deny/NA を導かない。
- `evaluationContext` はサービス別の収集証跡。App Service は `endpoint`（main/SCM、不明は null）、main/SCM 別規則一覧、`ipSecurityRestrictionsDefaultAction` / `scmIpSecurityRestrictionsDefaultAction` / `scmIpSecurityRestrictionsUseMain` と必要な IP/Service Tag/ヘッダー等の条件を保存する。SCM が main を継承する場合は main の規則と default を採用。default の null は取得済み未設定のみ（取得不可は Unavailable と不足フィールド名を記録）。未一致時は明示 default 優先、未設定なら**規則が Allow/Deny を問わず 1 件以上で暗黙 Deny、0 件で暗黙 Allow**。要求先・継承・先行規則条件・必要な既定が不明なら Unknown。
- APIM の `evaluationContext` は `requestScope`（gateway/workspace/API/revision/operation と秘密を除く subscription スコープ）、`productApplicability`、`scopePolicies`、`effectiveInboundPolicy`、`effectivePolicyResolved` を保持。workspace は該当時、product は要求の subscription 等に応じて適用し、全 product を無条件に混ぜない。各 inbound セクションの **`<base/>` の有無・配置**に従い継承・実行順を解決する。base が無ければ親を継承しない。条件・式・fragment も対象要求で解決できなければ Unknown。実効ポリシーに ip-filter が無いことを確認済みの場合のみこの制御は Allow（制限なし）。
- APIM 規則には `scope` / `sequence`（実効実行順・不明は null）を付け、`priority=null` とする（スコープで優先度を捏造しない）。`access` は構成値 allow→Allow / forbid→Deny（式未解決は null）であり非一致時の結果ではない。継承されない規則は `scopePolicies` に保持し実効列へ混ぜない。安定キーは `scope+sequence+name`。
- collector は収集値まで、evaluator はレイヤ `matched/decision/reason`・各規則の `matched` のみ更新し、規則本体は変更しない。未評価の規則は `matched=null`。`summary.unknownLayerCount` はレイヤ Unknown 数、`summary.meetsDesired=gap.meets`。

### 描画契約

- CSS 用 `OVERALL_DECISION` / `DECISION` は enum のまま、表示用 `OVERALL_DECISION_LABEL` / `DECISION_LABEL` は「許可（Allowed/Allow）」「拒否（Denied/Deny）」「判定不可（Unknown）」「対象外（NA）」へ対応させる。総合の表示トークン `GAP_OVERALL` も同じ対応。`MEETS_DESIRED`/`GAP_MEETS` は null＝判定不可、true＝はい、false＝いいえ。null を充足や不一致へ変換しない。
- `dec-Unknown` / `v-Unknown` は警告色、NA は灰色。Unknown は図の HOP_ITEMS に「確認不可・経路候補」として残し、未解決経路を確定接続として説明しない。Unknown の提案なしは「判定不可のため変更提案なし。未確認事項の解消・再評価が必要」と表示する。

## 生成手順（読み込み → 置換 → 検証ゲート）

1. `findings.json` テンプレを読み、`{{TOKEN}}` を実値に置換、各配列を実データ数だけ複製して `create_file` で書き出す（コメントキー `//` と `_example` は削除）。
2. 各 HTML テンプレを読み、`{{TOKEN}}` を置換、`<!-- BEGIN X -->`〜`<!-- END X -->` 区域は**内部の 1 行 / 1 ブロックを実データ件数分複製**して書き出す。**0 件でも `<h2>`・テーブルを削除しない／`<tbody>` を空にしない**——フォールバック行を **1 回だけ**出力する。先頭コメントを削除する。
3. `evaluated-rules.csv` テンプレを読み、ヘッダはそのまま `{{RULE_ROWS}}` を全データ行に置換する（**カンマ/改行/二重引用符を含む値は RFC 4180 で二重引用符囲み**）。
4. CSV を UTF-8 BOM 付きで再保存する。
5. **検証ゲート（必須・全合格まで確定しない）**: 「生成後チェック」を端末の READ コマンドで実行し、不合格なら当該ファイルを再生成して再検証する。

出力に `{{...}}` や `<!-- BEGIN/END -->` マーカー、テンプレート先頭コメントを残さないこと。

## CSV 行の生成ルール

- `evaluated-rules.csv`: `layer,ruleName,priority,direction,access,protocol,sourceOrDestination,portRange,matched,layerDecision`
  - `matched` は true＝`はい` / false＝`いいえ` / null＝`確認不可`。`layerDecision` は当該レイヤの enum（`Allow`/`Deny`/`Unknown`/`NA`）。
  - 値にカンマ・改行・二重引用符を含む場合は二重引用符で囲み、内部の `"` は `""` にエスケープする（RFC 4180）。
  - 取得できない項目は空欄にせず「確認不可」と理由を記載する（権限不足と確認できた場合のみ「取得不可（Reader の範囲外）」）。APIM の priority=null 等、非適用を確認済みの項目は「対象外」とし、未取得と混同しない。
  - 規則 0 件の Unknown/NA レイヤに合成行を作らない（ヘッダは 10 列のまま）。CSV は規則明細であり全経路の評価完了を示さない。総合・不足証跡は findings.json と HTML を併読する。

## 対象範囲（経路レイヤ）

- **NSG**（サブネット / NIC・優先度・既定規則・ASG）、**App Service アクセス制限**（main/SCM 別規則・明示 default・継承・VNet 統合）、**API Management**（要求に適用する global/workspace/product/API/operation の実効 ip-filter・base 継承・VNet NSG・プライベートエンドポイント）、**Azure Firewall + ルートテーブル**（UDR 経由の経路・ネットワーク/アプリケーション（FQDN）ルール）、**境界**（Public IP・Load Balancer・Application Gateway・Front Door）、**PaaS ファイアウォール**（Storage/SQL 等のサービス FW・サービス/プライベートエンドポイント）。
- レイヤは評価順（送信元側 → 対象側）に `order` を付けて並べる。対象リソース種別に存在しないレイヤは `applicable=false`（判定 NA）。

## 機密 / 公開ポリシー

- `reports/` 配下はローカル限定（`.gitignore` 済み・コミットしない）。実 ID / 実 IP は生成レポートに記載してよいが、**シークレット / 接続文字列 / パスワードは記載しない**。
- 提案の az / Bicep に実 ID・実 IP を書く場合もローカル限定であることを前提とし、公開ファイル・コミット対象には転記しない。
