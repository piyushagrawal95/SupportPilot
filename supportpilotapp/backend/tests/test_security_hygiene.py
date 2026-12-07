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
