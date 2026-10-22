# ========================================================================
#   About This File
# ========================================================================

"""
Points every test at a disposable database before anything can import
app or config.

Importing app.py runs create_app() at module level (see its own
docstring), which boots against whatever DATABASE_PATH currently
resolves to. config.py reads every setting from os.environ the moment
its Config class body runs, which is the first time anything imports
config.py, and app.py does that as its own first import. So every
override below has to land in os.environ before that happens.

pytest imports every conftest.py in a directory before it collects any
test module inside it, so the module-level code here always runs ahead
of the first "from app import create_app" in the suite, whichever test
file happens to hit it first. Nothing here is a fixture function on
purpose: a fixture does not run until a test actually asks for it, by
which point collection, and the import this is guarding against, has
already happened.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tests" / "fixtures"))

from seed import build_fixture_database  # noqa: E402

# A fresh folder per session, outside data/
_SESSION_DIR = tempfile.mkdtemp(prefix="treks-tests-")
atexit.register(shutil.rmtree, _SESSION_DIR, True)

TEST_DATABASE_PATH = str(Path(_SESSION_DIR) / "places.db")

assert not TEST_DATABASE_PATH.startswith(str(REPO_ROOT / "data")), (
    "Refusing to point the test database at the real library"
)

build_fixture_database(TEST_DATABASE_PATH)

os.environ["DATABASE_PATH"]        = TEST_DATABASE_PATH

# Empty; chat_db.py derives it from DATABASE_PATH
os.environ["CHAT_DB_PATH"]         = ""
os.environ["SECRET_KEY"]           = "test-secret-key-not-for-production"
os.environ["FLASK_ENV"]            = "testing"

os.environ["GOOGLE_CLIENT_ID"]     = ""
os.environ["GOOGLE_CLIENT_SECRET"] = ""
os.environ["ANTHROPIC_API_KEY"]    = "sk-test-not-a-real-key"
os.environ["GOOGLE_MAPS_API_KEY"]  = "test-not-a-real-key"