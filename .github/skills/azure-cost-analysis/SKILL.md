---
name: 'azure-cost-analysis'
description: 'Azure リソースをコスト最適化の観点で読み取り専用分析する。'
---

## 起動と委譲

VS Code（Copilot ハーネス）と GitHub Copilot app 用の入口。`azure-resource-analyst` を選択済みならこの本文をそのまま実行する。それ以外は `agent` の委譲ツールで同エージェントに利用者の入力と以下の本文を渡す。見つからなければ代行せず停止し、利用者に同エージェントでの開始を案内する。対象・観点の承認前に分析用データを収集しない。委譲前には質問せず、承認は Orchestrator が取得する。

# コスト最適化分析（Cost Optimization Analysis）

この prompt は `cost` を評価観点の事前選択として `azure-resource-analyst` Orchestrator に渡す。対象と観点の承認後、共通 Collector → `azure-cost-specialist` → fan-in → Report Writer の順で委譲する。複数観点が指定された場合、選択された Specialist は同一 fan-out フェーズで並列起動する。

対象の Azure リソースを **コスト最適化** の観点で分析してください。
分析は RG 単位で行います。対象は「テナント/サブスクリプション/RG（単一RG）」または「テナント/サブスクリプション（配下の全RG）」の2パターンです。未確定の場合は、現在のコンテキストを提示してどちらの対象かを確認し、承認を得てから分析します。

## 収集する情報（読み取り専用）

- Azure MCP ツールを優先し、利用不可なら Azure CLI (`az`) を代替提示する。
- 主なチェック対象:
  - 停止中でも割り当て済み（deallocate されていない）で課金が続く VM
  - 未接続の Managed Disk / 未関連付けの Public IP など未使用リソース
  - 過剰なサイズ・SKU（オーバープロビジョニング）
  - 低稼働リソース、古い世代の SKU
  - リザーブドインスタンス / Savings Plan / 自動シャットダウンの適用余地

## 出力

分析は **Azure Well-Architected Framework（コスト最適化）** に則って行い、
次の列を持つ表で、優先度順に指摘を示してください。

表の直前に **準拠率（カバレッジ%）＋評価ラベル**（🟢良好80–100% / 🟡要改善50–79% / 🔴要対応0–49%。達成度ではない）と、改善点の優先度比率・件数を示す。
また **できている点（強み）** を必ず併記する（実構成の根拠に基づき、推測しない）。

| 優先度 | リソース種別 | 指摘 | 推奨アクション | トレードオフ | 根拠（参考） |
| --- | --- | --- | --- | --- | --- |

「根拠（参考）」には、その指摘に**強く関連する具体的な WAF/Microsoft Learn のガイド**（柱のトップページではなく、チェックリスト項目のガイド等）を記載。
一般的な参照先: <https://learn.microsoft.com/azure/well-architected/cost-optimization/> （チェックリスト: <https://learn.microsoft.com/azure/well-architected/cost-optimization/checklist>）

最後に、想定される削減効果を **概算（目安）** として述べ、次に着手すべき項目を優先順位付きでまとめてください。
分析結果は `usecases/001-azure-resource-analysis/reports/<YYYYMMDD-HHmmss>/`（フォルダ）に保存します（ダッシュボード `index.html`＋この観点の詳細ページ＋構成図 `architecture.html`）。ローカル限定なので `<...>` は実値に置換。保存前にプレースホルダ残存・根拠リンク・強み/トレードオフ・サマリ整合をレビュー。同日複数回でも上書きせず、コミットはしない。

## 注意

- 破壊的操作は行わず、推奨アクションの提示に留める。
- レポートは `report-template/*.html` を複製しトークンを置換して作る。**Python / PowerShell 等の生成スクリプト（`.py` / `.ps1` 等）は作らず・実行しない**（`Copy-Item` 等のシェルコピーでも作らない）。
- リポジトリにコミットするドキュメントでは実 ID・リソース名を含めずプレースホルダを使う（ローカル保存のレポートは実値可、シークレットは除く）。
- コスト値は環境・期間で変動するため目安として扱う。
