"""The test suite never touches the real settings folder: it gets a private SEATMATE_HOME."""
import atexit
import os
import shutil
import tempfile

if not os.environ.get("SEATMATE_HOME"):
    _home = tempfile.mkdtemp(prefix="seatmate-test-home-")
    os.environ["SEATMATE_HOME"] = _home
    atexit.register(shutil.rmtree, _home, True)
