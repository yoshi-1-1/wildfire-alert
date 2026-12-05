# wildfire-alert

[![CI](https://github.com/yoshi-1-1/wildfire-alert/actions/workflows/ci.yml/badge.svg)](https://github.com/yoshi-1-1/wildfire-alert/actions/workflows/ci.yml)

気象庁の防災情報JSONおよび過去気象データ（アメダス・官署）を取得し、各自治体（消防本部等）の条例基準に基づいて**林野火災注意報・林野火災警報**の発令基準到達状況を判定するオープンソースのCLIツールです。Webhookでの自動通知機能を備えています。

総務省消防庁が示すモデル基準に準拠した標準テンプレート（`configs/standard_template.json`）と自治体別設定ファイル（`configs/*.json`）を備えており、発令期間・降水量・乾燥／強風注意報の連動条件・対象観測所をJSONで定義することで、全国の自治体基準に柔軟に対応できます。

---

## 開発背景 (Background)

開発者は元消防職員として24年間勤務したのち、防災・インフラ領域のシステム開発に携わることを目指し、現在 **42 Tokyo** にてソフトウェアエンジニアリングを学んでいます。

退職前に林野火災注意報・警報の判定や運用業務に携わった経験から、気象条件（複数日の累積降水量や乾燥・強風注意報の発表状況など）を日々手作業で確認・照合する現場の運用負荷に課題を感じていました。

「国（消防庁）の標準基準や各自治体の条例基準を外部設定ファイル（JSON）として切り出し、気象庁のオープンデータから自動判定できる仕組みをOSSとして公開すれば、全国の消防本部や自治体職員の負担軽減につながるのではないか」という思いから、本プロジェクトを開発しています。

---

## アーキテクチャと設計判断 (Architecture & Design Decisions)

日本の消防本部や自治体では、総務省ガイドラインに基づく閉域ネットワーク（LGWAN等）や厳格なセキュリティ審査のもとで業務用端末が運用されており、庁内インフラへ新規サーバーや常駐ソフトウェアを持ち込むには高い制度的・予算的ハードルがあります。

本ツールはそうした現場の制約を前提に、**「庁内ネットワークに一切入り込まない外部補助ツール」**として設計しています。

```mermaid
flowchart LR
    subgraph Scheduler["外部スケジューラ（定時トリガー）"]
        GAS["Google Apps Script<br/>(JST 07:00台 / 17:00台)"]
    end

    subgraph External["外部公開データ（気象庁）"]
        JMA_JSON["防災情報 JSON<br/>(実況降水量・注意報)"]
        JMA_HTML["過去統計表 HTML<br/>(官署5桁 / アメダス4桁)"]
    end

    subgraph GitHub["GitHub Actions（daily-check.yml）"]
        Config["configs/*.json<br/>(自治体条例・観測所定義)"]
        Cache[("actions/cache<br/>(data/precip_history.json)")]
        Runner["wildfire-alert CLI<br/>(fetcher / evaluator / notifier)"]
        Config --> Runner
        Cache <-->|世代保存・復元| Runner
    end

    subgraph Notify["通知先（既存メッセージ基盤）"]
        Webhook["Discord / Slack / ntfy.sh<br/>(モバイル端末等で即時受信)"]
    end

    GAS -->|workflow_dispatch<br/>最小権限 PAT| Runner
    JMA_JSON --> Runner
    JMA_HTML --> Runner
    Runner -->|基準到達時のみプッシュ| Webhook
```

### 設計上の意思決定

1. **庁内ネットワークに入り込まない疎結合設計**:
   庁内LANや閉域網への接続・常駐を一切行わず、公開されている気象庁オープンデータのみを外部環境（GitHub Actions）で取得・判定し、既存のメッセージ基盤へ Webhook 通知する構成としました。庁内インフラへの影響やセキュリティ審査の負荷を抑えつつ、職員のスマートフォン等で基準到達を即時把握できます。
2. **サーバー維持コストゼロのステートレス運用と外部スケジューラ分離**:
   専用サーバー（VPSやクラウドインスタンス）を常時稼働させる場合、OSのセキュリティパッチ適用・死活監視・月額コストが発生します。本ツールは GitHub Actions（`daily-check.yml`）と `actions/cache` による降水量履歴の世代管理を組み合わせることで、インフラ維持費ゼロ・最小権限（`permissions: contents: read`）での運用を実現しています。また、GitHub Actions ネイティブの `schedule`（cron）は共用ランナー負荷による大幅遅延やスキップが発生しうるため、定時発火の責務を Google Apps Script（GAS）の時間主導型トリガーへ分離し、単一リポジトリ限定の Fine-grained PAT（`Actions: Read and write` のみ付与）を用いて REST API（`workflow_dispatch`）から確実にキックする疎結合構成を採用しました。なお、キャッシュが期限切れや破損で消失した場合でも、初回起動時の過去30日自動補完ロジックにより自己修復します。
3. **UIを持たない CLI ＋ Webhook 通知への絞り込み（引き算の設計）**:
   Webダッシュボードを独自に構築・ホスティングすると認証管理や画面保守の負債が増えるため、本ツールは判定と通知のバックエンド処理に徹し、通知受信側の既存アプリ（Discord / Slack / ntfy.sh）をそのまま UI として活用する設計としています。
4. **自治体条例の外部JSON分離と観測所種別の自動判別**:
   自治体ごとに異なる発令期間・降水量閾値・区域分割・連動注意報を `configs/*.json` に外出しし、Pydantic で型検証しています。さらに `block_no` の桁数（地上気象観測所5桁／アメダス4桁）に応じて取得先URLとHTML集計列を自動切り替えし、コード改修なしで他自治体へ横展開できるようにしています。

---

## 主な機能

- **標準テンプレート＆自治体別外部JSON設定 (`--config`)**:
  - 国（総務省消防庁）モデル基準に準拠した標準テンプレート（`configs/standard_template.json`）を同梱
  - 自治体ごとの発令期間・降水量閾値（前3日・前30日・当日除外）・乾燥／強風注意報の連動条件・複数区域の観測所構成をJSONで柔軟に管理
- **30日降水量履歴の自動補完とローカルキャッシュ**: 初回実行時に気象庁の過去統計表から不足分を取得し、ローカルJSON（`data/precip_history.json`）へ蓄積して次回以降の通信量を最小化
- **Webhook 自動通知連携 (`--webhook-url`)**: 注意報・警報の基準到達時に、Discord・Slack・ntfy.sh や汎用 JSON Webhook へ判定レポートを自動送信（`.env` または環境変数 `WILDFIRE_WEBHOOK_URL` に対応）
- **サーバー負荷への配慮**: 同一実行プロセス内のURLメモリキャッシュ、指数バックオフ付きリトライ、アクセス間隔制御（`1.0s`）、明示的な `User-Agent` ヘッダを実装

---

## 同梱設定ファイル一覧 (`configs/`)

| ファイルパス | 用途・概要 |
| :--- | :--- |
| `configs/standard_template.json` | **国（総務省消防庁）モデル基準準拠の標準テンプレート**。他自治体向け設定を作成する際のベースファイル（サンプル観測所：東京） |
| `configs/nara.json` | **奈良県広域消防組合向け実用プリセット**。北部・南部の2区域分割構成と管内6観測所（官署1・アメダス5）を定義 |

---

## セットアップ

Python 3.11 以上が必要です。

```bash
git clone https://github.com/yoshi-1-1/wildfire-alert.git
cd wildfire-alert
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

*(※ macOS で公式インストーラ版 Python を使用している場合は、HTTPS 通信時の SSL 証明書エラーを防ぐため初回のみ `"/Applications/Python 3.15/Install Certificates.command"` を実行してください)*

---

## 使い方

### 1. 標準テンプレートで動作確認する

同梱の総務省消防庁モデル基準テンプレート（`configs/standard_template.json`）を指定して実行します。

```bash
PYTHONPATH=src python3 -m wildfire_alert.main --config configs/standard_template.json
```

### 2. 自治体別プリセットを指定して実行する

奈良県広域消防組合向け設定（`configs/nara.json`）を指定して実行します。

```bash
PYTHONPATH=src python3 -m wildfire_alert.main --config configs/nara.json
```

### 3. オプション一覧

| オプション | 説明 | デフォルト |
| :--- | --- | --- |
| `-c`, `--config <PATH>` | 自治体設定JSONファイルのパス | 省略時は奈良県広域消防組合プリセット |
| `--history <PATH>` | 過去降水量キャッシュJSONの保存先 | `data/precip_history.json` |
| `--webhook-url <URL>` | 通知先Webhook URL（Discord / Slack / ntfy.sh / 汎用JSON） | 環境変数 `WILDFIRE_WEBHOOK_URL` |
| `--notify-all` | 全区域が発令なし（`NORMAL`）の場合でも通知を送信 | 指定時のみ有効（デフォルトは発令時のみ通知） |

### 4. Webhook 通知を有効にする（Discord / Slack / ntfy.sh）

いずれかの区域で **林野火災注意報（ADVISORY）** または **林野火災警報（WARNING）** の基準に到達した際、指定した Webhook URL へ判定レポートを自動送信できます。

1. テンプレートをコピーして `.env` を作成し、発行した Webhook URL を記入します（`.env` は `.gitignore` で除外されています）。

   ```bash
   cp .env.example .env
   ```

   ```env
   WILDFIRE_WEBHOOK_URL="https://discord.com/api/webhooks/your_id/your_token"
   ```

2. 通常の判定コマンドを実行すると、基準到達時のみ自動で通知が送信されます（発令なし時の疎通確認には `--notify-all` を付与します）。

   ```bash
   PYTHONPATH=src python3 -m wildfire_alert.main --config configs/nara.json --notify-all
   ```

   *(※ CLI引数 `--webhook-url` を指定した場合は `.env` や環境変数より優先されます)*

### 5. GitHub Actions で自動実行する（サーバーレス運用）

同梱のワークフロー（`.github/workflows/daily-check.yml`）を利用すると、ローカルPCを起動していなくてもクラウド上で自動判定・通知が実行されます。本ワークフローは `workflow_dispatch` をエントリポイントとしており、GitHub 画面からの手動実行および外部スケジューラ（Google Apps Script 等）からの API 呼び出しによる定時自動実行（毎日 JST 07:00台・17:00台）に対応しています。

1. 本リポジトリを Fork（またはテンプレート利用）します。
2. リポジトリの **Settings ＞ Secrets and variables ＞ Actions** を開き、**New repository secret** から以下を登録します。
   - **Name**: `WILDFIRE_WEBHOOK_URL`
   - **Secret**: 通知先の Webhook URL（改行を含めず 1 行で登録してください）
3. **Actions** タブから **Wildfire Alert Daily Check** を有効化します。
4. 動作確認を行う場合は、同画面の **Run workflow** から「基準未達（NORMAL）の場合でもテスト通知を送信する」にチェックを入れて手動実行します。
5. 定時自動実行を行う場合は、対象リポジトリのみに限定した Fine-grained PAT（`Actions: Read and write`）を発行し、外部スケジューラ（GAS の時間主導型トリガー等）から `POST /repos/{owner}/{repo}/actions/workflows/daily-check.yml/dispatches` を呼び出します。

> **運用仕様**: 実行タイムアウトは `3分` に設定されており、異常時は即座に終了します。過去30日分の降水量履歴（`data/precip_history.json`）は `actions/cache` により実行ごとに世代保存・復元され、万が一キャッシュが消えた場合も気象庁データから自動で再構築されます。

---

## 他自治体向け設定JSONの作成方法

標準テンプレートをコピーし、対象自治体のコード・観測所・条例基準に書き換えて `--config` で指定します。

```bash
cp configs/standard_template.json configs/my_municipality.json
```

### 設定項目の構造（`configs/standard_template.json`）

都道府県単位の共通コード（`prefecture_code`, `prec_no`）はトップレベルに1回だけ記述し、`stations` 配列に管轄区域ごとの観測所を定義します。

```json
{
  "municipality_name": "標準基準テンプレート（総務省消防庁モデル基準準拠）",
  "prefecture_code": "130000",
  "prec_no": "44",
  "criteria": {
    "season_start": { "month": 1, "day": 1 },
    "season_end": { "month": 5, "day": 31 },
    "exclude_if_snow_cover": true,
    "exclude_today_precip_min_mm": 1.0,
    "precip_3day_max_mm": 1.0,
    "precip_30day_max_mm": 30.0,
    "advisory_requires_dry_advisory": true,
    "warning_requires_gale_advisory": true
  },
  "stations": [
    {
      "zone_name": "管轄区域（サンプル：東京）",
      "station_id": "44132",
      "station_name": "東京",
      "block_no": "47662",
      "warning_area_code": "1310100"
    }
  ]
}
```

- **官署とアメダスの自動判別**: `block_no` が5桁（例：東京 `47662`、奈良 `47780`）の場合は地上気象観測所（官署）、4桁（例：針 `0630`）の場合はアメダスとして自動的に取得先URLと集計列を切り替えます（アメダス実況JSONの `station_id` は針 `64041` など各観測所IDを使用）。
- **複数区域への対応**: 管轄内に複数の消防署・気象区分がある場合は、`stations` 配列に要素を追加することで区域ごとに個別判定します。

---

## 今後の開発予定 (Roadmap)

- [ ] **対応自治体プリセットの拡充**: 全国の消防本部・自治体ごとの火災予防条例基準に対応したサンプル設定ファイル（`configs/*.json`）の追加

---

## 開発・テスト

静的解析（`flake8`, `mypy`）およびユニットテスト（`pytest`）で品質を検証しています。

```bash
flake8 src
mypy src
pytest -v
```

---

## データ出典・免責事項

- **出典**: 気象庁ホームページ（気象庁データを加工して作成）
- 本ツールは気象庁の公開データをもとに各自治体の条例基準を機械的に照合する参考ツールです。実際の林野火災注意報・警報の発令状況については、必ず各自治体・消防本部の公式発表をご確認ください。

---

## フィードバック・貢献 (Contributing)

バグ報告、機能改善の提案、および他自治体向け設定ファイル（`configs/*.json`）の追加は歓迎します。

- 不具合や改善点にお気づきの際は、本リポジトリの **GitHub Issues** よりお気軽にご連絡ください。
- 他自治体の条例基準や観測所マッピングを追加いただける場合は、`configs/standard_template.json` をベースに作成した設定ファイルを Pull Request でお送りいただければ幸いです。

---

## 開発プロセスについて（AI駆動開発と品質担保）

本リポジトリは、**LLMとのペアプログラミング（AI駆動開発）**を積極的に取り入れて開発しています。実装コードのドラフト作成、HTMLパーサやテストコードの生成、GitHub Actions ワークフローの構築など、コーディング工程の多くに LLM を活用して開発スピードを高めています。

一方で、LLM の出力をブラックボックスのまま採用せず、以下の意思決定と検証プロセスは開発者自身が一次情報（気象庁データ仕様・各自治体条例・現場運用要件）と照合し、責任を持って完遂しています。

- **要件定義とアーキテクチャの意思決定**: 現場の閉域網制約を踏まえた「庁内ネットワークに入り込まない疎結合構成」の選定、不要となったダッシュボード機能の削除（引き算の設計）、および自治体別設定スキーマ（JSON）の設計
- **一次情報・実測データによる検証と修正**: 気象庁の地上気象観測所（5桁）とアメダス（4桁）の仕様差異や実際の観測所IDマッピングのズレを実データと突き合わせて特定・修正
- **機械的な品質ゲートの構築**: `mypy --strict`・`flake8`・`pytest` および GitHub Actions CI を導入し、AI 生成コードを含む全変更に対して型安全性と動作を継続的に検証
