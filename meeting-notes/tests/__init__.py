"""The test suite never touches the real settings folder: it gets a private MEETING_NOTES_HOME."""
import atexit
import os
import shutil
import tempfile

if not os.environ.get("MEETING_NOTES_HOME"):
    _home = tempfile.mkdtemp(prefix="meeting-notes-test-home-")
    os.environ["MEETING_NOTES_HOME"] = _home
    atexit.register(shutil.rmtree, _home, True)
