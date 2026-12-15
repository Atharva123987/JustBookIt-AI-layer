import os
import sys

os.environ.setdefault("BACKEND_URL", "http://backend.test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
