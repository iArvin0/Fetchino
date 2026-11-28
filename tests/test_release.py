import importlib.util
from pathlib import Path
from zipfile import ZipFile

from fetchino.admin import Admin


def test_delegated_admin_permissions_fail_closed(config, db, bot):
    db.execute("INSERT INTO admins VALUES(2,'admin')")
    admin = Admin(config, db, bot)
    assert admin.permitted(2, "stats")
    assert not admin.permitted(2, "future_dangerous_action")
    assert not admin.permitted(2, "backup")


def test_source_archive_excludes_runtime_and_secrets(tmp_path):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "package_source", root / "scripts/package_source.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tree = tmp_path / "source"
    tree.mkdir()
    for name in (".env.example", "Dockerfile.bot-api", "README.md"):
        (tree / name).write_text("example")
    (tree / ".github/workflows").mkdir(parents=True)
    (tree / ".github/workflows/ci.yml").write_text("example")
    for name in (
        ".env",
        "data/secret.sqlite3",
        "build/fetchino/old.py",
        "logs/secret.log",
        "fetchino/__pycache__/x.pyc",
    ):
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("PRIVATE_RUNTIME_SECRET")
    target = tmp_path / "source.zip"
    module.package(tree, target)
    with ZipFile(target) as archive:
        for name in archive.namelist():
            assert b"PRIVATE_RUNTIME_SECRET" not in archive.read(name)


def test_documentation_relative_links_resolve():
    import re

    root = Path(__file__).resolve().parents[1]
    for path in [root / "README.md", *list((root / "docs").glob("*.md"))]:
        for target in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            if "://" in target or target.startswith("#"):
                continue
            target = target.split("#")[0]
            assert (path.parent / target).exists(), f"Broken link in {path.name}: {target}"
