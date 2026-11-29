# wildfire-alert

気象庁の防災情報JSONおよび過去気象データ（アメダス・官署）を取得し、各自治体（消防本部等）の条例基準に基づいて**林野火災注意報・林野火災警報**の発令基準到達状況を判定するオープンソースのCLIツールです。

外部JSONファイル（`configs/*.json`）に発令期間・降水量・湿度・風速などの基準と対象観測所を定義することで、全国の自治体基準に柔軟に対応できます。

---

## 開発背景 (Background)

開発者は元消防職員（救助隊員・消防学校教官等）として24年間勤務したのち、防災・インフラ領域のシステム開発に携わることを目指し、現在 **42 Tokyo** にてソフトウェアエンジニアリングを学んでいます。

退職前に林野火災注意報・警報の判定や運用業務に携わった経験から、気象条件（複数日の累積降水量や乾燥・強風注意報の発表状況など）を日々手作業で確認・照合する現場の運用負荷に課題を感じていました。

「各自治体の条例基準を外部設定ファイル（JSON）として切り出し、気象庁のオープンデータから自動判定できる仕組みをOSSとして公開すれば、全国の消防本部や自治体職員の負担軽減につながるのではないか」という思いから、本プロジェクトを開発しています。

---

## 主な機能

- **外部JSONによる自治体別設定 (`--config`)**: 条例ごとの発令期間・降水量閾値（前3日・前30日・当日除外）・乾燥／強風注意報の連動条件・対象観測所をJSONで管理
- **30日降水量履歴の自動補完とローカルキャッシュ**: 初回実行時に気象庁の過去統計表から不足分を取得し、ローカルJSON（`data/precip_history.json`）へ蓄積して次回以降の通信量を最小化
- **サーバー負荷への配慮**: 同一実行プロセス内のURLメモリキャッシュ、指数バックオフ付きリトライ、アクセス間隔制御（`1.0s`）、明示的な `User-Agent` ヘッダを実装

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

---

## 使い方

### 1. 自治体設定ファイルを指定して実行（推奨）

同梱の奈良県広域消防組合向け設定（`configs/nara.json`）を指定して実行します。

```bash
PYTHONPATH=src python3 -m wildfire_alert.main --config configs/nara.json
```

### 2. オプション一覧

| オプション | 説明 | デフォルト |
| --- | --- | --- |
| `-c`, `--config <PATH>` | 自治体設定JSONファイルのパス | 省略時は奈良県広域消防組合プリセット |
| `--history <PATH>` | 過去降水量キャッシュJSONの保存先 | `data/precip_history.json` |

---

## 他自治体向け設定JSONの作成例

`configs/` 配下に以下のようなJSONファイルを作成して `--config` で指定します。都道府県単位の共通コード（`prefecture_code`, `prec_no`）はトップレベルに1回だけ記述します。

```json
{
  "municipality_name": "〇〇市消防本部",
  "prefecture_code": "290000",
  "prec_no": "64",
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
      "zone_name": "市内全域",
      "station_id": "64036",
      "station_name": "奈良",
      "block_no": "47780",
      "warning_area_code": "290010"
    }
  ]
}
```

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

## 開発プロセスについて（LLM活用の明記）

本リポジトリの設計レビュー、ボイラープレートコード生成、およびテストケース作成の一部において大規模言語モデル（LLM）を補助的に活用しています。すべてのコードは開発者自身が仕様検証・静的解析・ユニットテストを通過させた上で採用しています。
