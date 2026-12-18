VENV = .venv
PYTHON = $(VENV)/bin/python
PIP = $(VENV)/bin/pip
CONFIG = configs/nara.json

.PHONY: install run debug test lint clean fclean re

# 1. 仮想環境の作成と編集可能モードでの一括インストール
install: $(VENV)/bin/activate

$(VENV)/bin/activate: pyproject.toml requirements-dev.txt
	python3 -m venv $(VENV)
	$(PIP) install --require-hashes -r requirements-dev.txt
	$(PIP) install --no-deps -e .
	@touch $(VENV)/bin/activate

# 2. 判定プログラムの実行（デフォルトは奈良県広域の設定ファイルを使用）
run: install
	$(PYTHON) -m wildfire_alert.main --config $(CONFIG)

# 2.5 デバッガ(pdb)付きで実行
debug: install
	$(PYTHON) -m pdb -m wildfire_alert.main --config $(CONFIG)

# 3. ユニットテストの実行
test: install
	$(VENV)/bin/pytest

# 4. 静的解析（スタイルチェック＆厳格な型チェック）
lint: install
	$(VENV)/bin/flake8 src tests
	$(VENV)/bin/mypy --strict src tests

# 5. キャッシュファイルのみ削除（.venv は残す）
clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	rm -rf .pytest_cache .mypy_cache build *.egg-info

# 6. 仮想環境（.venv）も含めてすべて削除
fclean: clean
	rm -rf $(VENV)

# 7. ゼロから環境を再構築
re: fclean install
