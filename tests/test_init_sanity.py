from pathlib import Path


def test_initial_repository_scaffold_exists():
    # 仅验证仓库骨架初始化，不代表业务质量验证通过。
    root = Path(__file__).resolve().parents[1]
    required_files = (
        ".gitignore",
        "requirements.txt",
        "requirements-dev.txt",
        "AGENTS.md",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/workflows/ci.yml",
        ".github/workflows/risk-gate.yml",
    )
    missing = [path for path in required_files if not (root / path).is_file()]
    assert not missing, f"缺少初始化文件：{', '.join(missing)}"
