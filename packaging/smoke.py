"""Start the packaged app, check that it stays open, then close it."""
import os
import subprocess
import sys
import tempfile
import time

app = os.path.join("dist", "SaltSync", "SaltSync" + (".exe" if sys.platform == "win32" else ""))
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
    process = subprocess.Popen([app], env={**os.environ, "SALTSYNC_DATA": data})
    time.sleep(12)
    code = process.poll()
    process.kill()
    process.wait()
    if code is not None:
        sys.exit(f"SaltSync closed by itself with code {code}")
    if not os.path.isfile(os.path.join(data, "saltsync.db")):
        sys.exit("SaltSync opened but didn't create its memory")
print("The packaged app starts.")
