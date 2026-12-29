"""Build the Python executable archive from tracked release inputs only."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
target = root / "dist" / "RelayCode-v0.50.2.zip"
target.parent.mkdir(exist_ok=True)
paths = [root / name for name in (
    "MANIFEST.in", "__main__.py", "README.md", "SECURITY.md", "RELEASE.md", "CHANGELOG.md", "pyproject.toml",
    ".gitignore", "tools/package.py", ".github/workflows/checks.yml",
)]
if (root / "LICENSE").exists():
    paths.append(root / "LICENSE")
for package in ("relaycode", "relaycode/_checks"):
    paths.extend(sorted((root / package).glob("*.py")))
with ZipFile(target, "w", ZIP_DEFLATED) as out:
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("Unexpected link in release sources")
        out.write(path, path.relative_to(root))
print(target)
