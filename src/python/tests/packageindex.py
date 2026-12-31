"""One package index for a test that installs this tree's simplon (si#1461): the pages of the folder it serves, and PyPI's for every other
package. ONE, because two do not do: with PyPI as `PIP_EXTRA_INDEX_URL` pip took the released wheel of the same version and not ours
(measured 2026-12-31, pip 24.0), so the test ran another simplon than it said."""
import http.server
from pathlib import Path


class Index(http.server.SimpleHTTPRequestHandler):
    def send_head(self):
        if self.path.endswith("/") and not Path(self.translate_path(self.path)).exists():
            self.send_response(302)
            self.send_header("Location", f"https://pypi.org/simple/{self.path.strip('/').split('/')[-1]}/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        return super().send_head()

    def log_message(self, format, *args):  # noqa: A002 - the base class's name for it
        pass
