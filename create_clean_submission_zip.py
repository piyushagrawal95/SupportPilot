"""
Clean Submission Zip Creator for CloudNotes + SupportPilot.
Packages ONLY clean source code, strictly excluding:
- .env* (except .env.example) and *.env
- node_modules/
- venv/, .venv/
- __pycache__/, *.pyc, *.pyo
- .pytest_cache/, .cache/
- .git/
- dist/, build/
- *.zip
"""
import os
import zipfile
from pathlib import Path

EXCLUDE_DIRS = {
    "node_modules",
    "venv",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".cache",
    ".git",
    "dist",
    "build",
}

EXCLUDE_EXTENSIONS = {
    ".pyc",
    ".pyo",
    ".zip",
    ".env",
}

ALLOWED_ENV_FILES = {
    ".env.example",
}


def should_exclude(rel_path: Path) -> bool:
    parts = set(rel_path.parts)
    if parts & EXCLUDE_DIRS:
        return True
    name = rel_path.name
    if name in ALLOWED_ENV_FILES:
        return False
    if name.startswith(".env") or rel_path.suffix == ".env":
        return True
    if rel_path.suffix in EXCLUDE_EXTENSIONS:
        return True
    return False


def verify_zip_clean(zip_path: Path) -> None:
    """Fails loudly if any excluded secret, environment, cache, or binary artifact appears in the archive."""
    violations: list[str] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.namelist():
            rel = Path(member)
            if should_exclude(rel):
                violations.append(member)
    if violations:
        raise RuntimeError(f"Clean zip verification failed; forbidden entries found: {violations[:10]}")


def make_clean_zip(
    output_zip: str | Path = "CloudNotes-SupportPilot-Clean-Source.zip",
    root_dir: str | Path | None = None,
) -> Path:
    root = Path(root_dir).resolve() if root_dir is not None else Path(__file__).resolve().parent
    output_path = Path(output_zip)
    if not output_path.is_absolute():
        output_path = root / output_path
    if output_path.exists():
        output_path.unlink()

    print(f"Creating clean source package at: {output_path.name}")
    count = 0
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDE_DIRS)
            for f in sorted(files):
                full_path = Path(dirpath) / f
                rel_path = full_path.relative_to(root)
                if should_exclude(rel_path):
                    continue
                zipf.write(full_path, arcname=rel_path.as_posix())
                count += 1

    verify_zip_clean(output_path)
    size_mb = output_path.stat().st_size / (1024 * 1024)
    print(f"Successfully packaged {count} clean source files ({size_mb:.2f} MB).")
    return output_path


if __name__ == "__main__":
    make_clean_zip()
