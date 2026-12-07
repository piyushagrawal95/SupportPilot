"""Security hygiene checks for scripts and archive packaging."""
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = REPO_ROOT / "supportpilotapp" / "backend" / "scripts"
LEGACY_SCRIPTS_DIR = REPO_ROOT / "supportpilotapp" / "scripts"

FORBIDDEN_PASSWORDS = (
    "Test@1234",
    "SupportPilotAdmin2026!",
    "PriyaAgent2026!",
    "AnitaApprover2026!",
    "AuditorViewer2026!",
    "SupportPilotSecure2026!",
)


def test_only_one_scripts_directory_exists():
    assert SCRIPTS_DIR.is_dir()
    assert not LEGACY_SCRIPTS_DIR.exists(), "Duplicate supportpilotapp/scripts directory should be removed"


def test_no_hardcoded_passwords_in_scripts():
    for py_file in SCRIPTS_DIR.glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for secret in FORBIDDEN_PASSWORDS:
            assert secret not in text, f"Hardcoded password {secret!r} found in {py_file.name}"


def test_setup_staff_generates_strong_random_passwords():
    import importlib.util
    from app.api.auth import validate_password_strength

    spec = importlib.util.spec_from_file_location("setup_staff", SCRIPTS_DIR / "setup_staff.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    pw1 = mod.generate_strong_password()
    pw2 = mod.generate_strong_password()
    assert pw1 != pw2
    assert len(pw1) >= 12
    validate_password_strength(pw1)
    validate_password_strength(pw2)


def test_clean_submission_zip_excludes_secrets_and_artifacts(tmp_path):
    import importlib.util
    import zipfile

    spec = importlib.util.spec_from_file_location("create_clean_submission_zip", REPO_ROOT / "create_clean_submission_zip.py")
    zip_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(zip_mod)

    # Create allowed source and .env.example files
    (tmp_path / "README.md").write_text("hi", encoding="utf-8")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / ".env.example").write_text("KEY=example", encoding="utf-8")
    (tmp_path / "backend" / "app.py").write_text("print('ok')", encoding="utf-8")

    # Create forbidden files and directories
    for env_name in (".env", ".env.local", ".env.production", ".env.staging", "secret.env"):
        (tmp_path / "backend" / env_name).write_text("SECRET=123", encoding="utf-8")
    for d in ("venv", "node_modules", "dist", "__pycache__", ".pytest_cache"):
        p = tmp_path / "backend" / d
        p.mkdir()
        (p / "junk.txt").write_text("junk", encoding="utf-8")
    (tmp_path / "backend" / "mod.pyc").write_bytes(b"pyc")
    (tmp_path / "nested.zip").write_bytes(b"PK")

    out_zip = zip_mod.make_clean_zip(tmp_path / "out.zip", root_dir=tmp_path)
    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())

    assert names == {"README.md", "backend/.env.example", "backend/app.py"}


def test_verify_zip_clean_fails_when_secret_present(tmp_path):
    import importlib.util
    import zipfile
    import pytest

    spec = importlib.util.spec_from_file_location("create_clean_submission_zip", REPO_ROOT / "create_clean_submission_zip.py")
    zip_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(zip_mod)

    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("backend/.env", "SECRET=real")

    with pytest.raises(RuntimeError, match="forbidden entries"):
        zip_mod.verify_zip_clean(bad_zip)


def test_frontend_gitignores_ignore_env_files():
    for rel in ("cloudnotes/frontend/.gitignore", "supportpilotapp/frontend/.gitignore"):
        content = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert ".env" in content
        assert ".env.*" in content
        assert "!.env.example" in content


def test_only_env_example_files_exist_in_git_index():
    import subprocess
    res = subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    for line in res.stdout.splitlines():
        name = Path(line).name
        if name.startswith(".env") or line.endswith(".env"):
            assert name == ".env.example", f"Unexpected env file tracked in git: {line}"


def test_migrations_have_unique_sequential_prefixes_and_no_inline_ddl():
    for app_rel in ("cloudnotes/backend", "supportpilotapp/backend"):
        mig_dir = REPO_ROOT / app_rel / "migrations"
        files = sorted(mig_dir.glob("*.sql"), key=lambda p: p.name)
        prefixes = [f.name.split("_", 1)[0] for f in files]
        assert len(prefixes) == len(set(prefixes)), f"Duplicate migration prefix in {app_rel}: {prefixes}"

        main_text = (REPO_ROOT / app_rel / "app" / "main.py").read_text(encoding="utf-8").lower()
        assert "create table" not in main_text
        assert "alter table" not in main_text


def test_migration_runner_applies_pending_in_order_and_skips_applied(tmp_path):
    from unittest.mock import MagicMock
    from app.db.migrations import run_migrations

    (tmp_path / "001_first.sql").write_text("select 1;", encoding="utf-8")
    (tmp_path / "002_second.sql").write_text("select 2;", encoding="utf-8")

    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = [{"filename": "001_first.sql"}]
    db_pool = MagicMock()
    db_pool.connection.return_value.__enter__.return_value = conn

    applied = run_migrations(db_pool, migrations_dir=tmp_path)
    assert applied == ["002_second.sql"]
    executed_sql = [c.args[0] for c in conn.execute.call_args_list]
    assert "select 2;" in executed_sql
    assert "select 1;" not in executed_sql


def test_supportpilot_health_does_not_touch_db(mocker):
    from unittest.mock import MagicMock
    from fastapi.testclient import TestClient
    from app import main as sp_main

    bad_pool = MagicMock()
    bad_pool.connection.side_effect = AssertionError("/health must not touch DB")
    mocker.patch.object(sp_main, "pool", bad_pool)

    res = TestClient(sp_main.app).get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert bad_pool.connection.call_count == 0
