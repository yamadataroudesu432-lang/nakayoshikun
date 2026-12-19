"""改修の決まり（docs/PROJECT_RULES.md 5章・6章）と PR の雛形がそろっていること。

ユーザーの「03｜既存機能保護・機能追加・改修指示書」の報告の形（変更前・変更後・変更理由・
変更ファイル・影響範囲・テスト結果）と未確認の欄が、PR の雛形から消えないように見張る。
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / ".github" / "pull_request_template.md"
RULES = ROOT / "docs" / "PROJECT_RULES.md"

REPORT = ["変更前", "変更後", "変更理由", "変更ファイル", "影響範囲", "テスト結果"]


def _headings(text):
    return re.findall(r"^## (.+?)\s*$", text, flags=re.M)


def test_pr_template_has_report_sections():
    heads = _headings(TEMPLATE.read_text(encoding="utf-8"))
    for name in REPORT + ["未確認のこと", "版の判定", "資料"]:
        assert name in heads, f"PR の雛形に「{name}」の欄が無い"
    # 報告の6つは指示書の順に並べる
    pos = [heads.index(n) for n in REPORT]
    assert pos == sorted(pos)


def test_pr_template_lists_required_docs():
    text = TEMPLATE.read_text(encoding="utf-8")
    for doc in ["CHANGELOG.md", "FEATURES.md", "TEST_REPORT.md", "CHANGE_IMPACT.md"]:
        assert doc in text


def test_rules_cover_instruction_03():
    text = RULES.read_text(encoding="utf-8")
    for sec in ["### 5.1 作業前", "### 5.2 実装時", "### 5.3 実装後", "## 6. 変更内容の報告"]:
        assert sec in text
    items = [
        "現在のソースコードを調査する", "既存機能を把握する", "関連ファイルを特定する",
        "データベースへの影響を調査する", "APIへの影響を調査する", "他機能への影響を調査する",
        "起動・終了処理への影響を調査する",
        "既存機能を壊さない", "不要なコードを削除しない", "既存データとの互換性を維持する",
        "同じ処理を重複実装しない", "エラー処理を実装する", "ログを適切に残す",
        "必要なテストを追加する", "将来の拡張性を考慮する",
        "追加機能をテストする", "関連する既存機能を再テストする", "回帰テストを実施する",
        "ドキュメントを更新する", "バージョン番号を判定する", "CHANGELOG.mdを更新する",
        "FEATURES.mdを更新する", "TEST_REPORT.mdを更新する",
        "必要に応じてREADMEや操作説明書も更新する",
    ]
    for item in items:
        assert f"| {item} |" in text, f"指示書の「{item}」が PROJECT_RULES に無い"
    for name in REPORT:
        assert f"| {name} |" in text
    assert "完了にしない" in text
    assert "pull_request_template.md" in text


def test_required_docs_exist():
    for name in ["CHANGELOG.md", "FEATURES.md", "TEST_REPORT.md", "CHANGE_IMPACT.md", "DECISIONS.md"]:
        assert (ROOT / "docs" / name).is_file()
