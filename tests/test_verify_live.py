from pathlib import Path
import tempfile

from scripts.verify_live import ROOT, make_verification_database


def test_live_verification_uses_unique_database_outside_project_data():
    directory, database = make_verification_database()
    try:
        assert database.parent.is_dir()
        assert database.parent.parent == Path(tempfile.gettempdir())
        assert database != ROOT / "data" / "live_verification.db"
        assert not database.exists()
    finally:
        directory.cleanup()
