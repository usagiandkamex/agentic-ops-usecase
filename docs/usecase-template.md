<!--
ユースケース雛形。
このファイルをコピーして usecases/<NNN>-<usecase-name>/README.md を作成してください（例: usecases/002-xxx/）。
エージェント/スキル/インストラクションの実体は、VS Code（Copilot ハーネス）と
GitHub Copilot app が検出する .github/{agents,skills,instructions}/ に配置してください。
エージェント/インストラクションは `<NNN>-`、スキルは `<name>/SKILL.md` としてください。
角括弧 [ ] の箇所を置き換え、不要なセクションは削除して構いません。
Public リポジトリのため、実 ID / リソース名 / 個人情報は書かず、プレースホルダを使うこと。
-->

# ユースケース: [ユースケース名]

## 概要

[このユースケースが解決する IT Ops の課題を1〜3文で説明する]

## 背景 / 課題

- [なぜこのユースケースが必要か]
- [従来の手作業やその課題]

## 目的 / 期待効果

- [このユースケースで得られる成果・効果]

## 前提条件

- [必要なツール・権限・環境。例: Azure サブスクリプションへの Reader 権限]
- [利用する MCP / CLI など。例: Azure MCP、Azure CLI (`az`)]
- VS Code（Copilot ハーネス）または GitHub Copilot app。[共通設定と受け入れ確認](copilot-clients.md)に従う。
  <!-- 雛形を usecases/<NNN>-<usecase-name>/README.md にコピーした後、上記リンク先を ../../docs/copilot-clients.md に変更し、このコメントを削除してください。 -->

## 利用するエージェント

実体は両クライアントが検出する `.github/` 配下に配置する。エージェントは `target: github-copilot` を指定する。

| 種別 | ファイル | 呼び出し | 役割 |
| --- | --- | --- | --- |
| エージェント | `.github/agents/<NNN>-[name].agent.md` | エージェント選択 | [役割] |
| スキル | `.github/skills/<name>/SKILL.md` | `/<name>` | [対象エージェントに入力・事前選択を渡す。未検出なら代行せず停止] |
| インストラクション | `.github/instructions/<NNN>-[name].instructions.md` | 自動適用 | [役割] |

## 手順

1. [ステップ1]
2. [ステップ2]
3. [ステップ3]

## 出力例

```text
[エージェントが生成するレポートや結果のサンプル。実値はプレースホルダに置き換える]
```

## 注意事項

- [破壊的操作の有無、コスト、権限、注意すべき点]
- 実 ID / リソース名 / 個人情報 / シークレットを含めないこと。

## 参考リンク

- [関連ドキュメントへのリンク]
