# wildfire-alert

[![CI](https://github.com/yoshi-1-1/wildfire-alert/actions/workflows/ci.yml/badge.svg)](https://github.com/yoshi-1-1/wildfire-alert/actions/workflows/ci.yml)

気象庁の防災情報JSONおよび過去気象データ（アメダス・官署）を取得し、各自治体（消防本部等）の条例基準に基づいて**林野火災注意報・林野火災警報**の発令基準到達状況を判定するオープンソースのCLIツールです。

総務省消防庁が示すモデル基準に準拠した標準テンプレート（`configs/standard_template.json`）と自治体別設定ファイル（`configs/*.json`）を備えており、発令期間・降水量・乾燥／強風注意報の連動条件・対象観測所をJSONで定義することで、全国の自治体基準に柔軟に対応できます。

---

## 開発背景 (Background)

開発者は元消防職員として24年間勤務したのち、防災・インフラ領域のシステム開発に携わることを目指し、現在 **42 Tokyo** にてソフトウェアエンジニアリングを学んでいます。

退職前に林野火災注意報・警報の判定や運用業務に携わった経験から、気象条件（複数日の累積降水量や乾燥・強風注意報の発表状況など）を日々手作業で確認・照合する現場の運用負荷に課題を感じていました。

「国（消防庁）の標準基準や各自治体の条例基準を外部設定ファイル（JSON）として切り出し、気象庁のオープンデータから自動判定できる仕組みをOSSとして公開すれば、全国の消防本部や自治体職員の負担軽減につながるのではないか」という思いから、本プロジェクトを開発しています。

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

- **官署とアメダスの自動判別**: `block_no` が5桁（例：東京 `47662`、奈良 `47780`）の場合は地上気象観測所（官署）、4桁（例：針 `0631`）の場合はアメダスとして自動的に取得先URLと集計列を切り替えます。
- **複数区域への対応**: 管轄内に複数の消防署・気象区分がある場合は、`stations` 配列に要素を追加することで区域ごとに個別判定します。

---

## 今後の開発予定 (Roadmap)

- [x] **自動通知機能（Webhook 連携）**: 発令基準到達時に Discord・Slack・ntfy.sh 等へ自動でアラートレポートを配信する連携機能
- [ ] **Webダッシュボード機能**: 複数観測所の降水量推移（前3日・前30日累積値）や注意報・警報の判定ステータスをブラウザ上で一覧・可視化できるUIの提供
- [ ] **対応自治体プリセットの拡充**: 全国の消防本部・自治体ごとの火災予防条例基準に対応したサンプル設定ファイル（`configs/*.json`）の追加

---

## 開発・テスト

静的解析（`flake8`, `mypy --strict`）およびユニットテスト（`pytest`）で品質を検証しています。

```bash
flake8 --max-line-length=88 src tests
mypy --strict src tests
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

## 開発プロセスについて（LLM活用の明記）

本リポジトリの設計レビュー、ボイラープレートコード生成、およびテストケース作成の一部において大規模言語モデル（LLM）を補助的に活用しています。すべてのコードは開発者自身が仕様検証・静的解析・ユニットテストを通過させた上で採用しています。
