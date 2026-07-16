"""Launch the reserving engine web UI: python app.py -> http://127.0.0.1:5051"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from reserving.webapp import app

if __name__ == "__main__":
    # Port 5051: macOS AirPlay occupies 5000, so avoid Flask's default.
    app.run(host="127.0.0.1", port=5051, debug=False)
