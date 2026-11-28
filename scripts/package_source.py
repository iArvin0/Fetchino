"""Create a clean GitHub-ready source archive without runtime files or credentials."""

from __future__ import annotations

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT_FILES = {
    ".gitignore",
    ".gitattributes",
    ".dockerignore",
    ".env.example",
    "Dockerfile",
    "Dockerfile.bot-api",
    "compose.yaml",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "run.py",
    "README.md",
    "LICENSE",
    "SECURITY.md",
    "THIRD_PARTY.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "MANIFEST.in",
}
TREES = {"fetchino", "tests", "docs", "scripts", ".github"}
IGNORE = {"__pycache__", ".pytest_cache", ".ruff_cache"}


def source_files(root):
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if not path.is_file() or path.is_symlink() or any(p in IGNORE for p in rel.parts):
            continue
        if path.suffix in {".pyc", ".db", ".sqlite3", ".log"} or path.name == ".env":
            continue
        if (len(rel.parts) == 1 and path.name in ROOT_FILES) or rel.parts[0] in TREES:
            yield path, rel


def package(root, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path, rel in source_files(root):
            archive.write(path, str(Path("Fetchino") / rel))
    with ZipFile(output) as archive:
        if archive.testzip():
            raise RuntimeError("Archive integrity failed")
        names = archive.namelist()
        assert "Fetchino/.env.example" in names
        assert "Fetchino/.github/workflows/ci.yml" in names
        assert "Fetchino/Dockerfile.bot-api" in names
    return len(names)


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=root / "dist/Fetchino-source.zip")
    args = parser.parse_args()
    count = package(root, args.output.resolve())
    print(f"Source archive verified: {count} files -> {args.output}")


if __name__ == "__main__":
    main()
