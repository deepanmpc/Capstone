import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# isolate the API tests' database / crops from any real data
os.environ.setdefault("LPR_DATA_DIR", tempfile.mkdtemp(prefix="lpr-test-"))
