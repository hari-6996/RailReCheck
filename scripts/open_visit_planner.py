"""Start this copy of RailReCheck on a free local port and open a verified available visit."""

import sys
import threading
import webbrowser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.web import create_app


def serve(inspection=False):
    app = create_app()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    app.config["SESSION_COOKIE_NAME"] = f"railrecheck_planner_{port}"
    base = f"http://127.0.0.1:{port}"
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        fetch = build_opener(ProxyHandler({}))
        if inspection:
            url = f"{base}/inspect"
            with fetch.open(url, timeout=15) as response:
                page = response.read().decode("utf-8")
            if 'id="automatic-scan"' not in page or 'rail break or sideways shift' not in page:
                raise RuntimeError("Run the inspection update again to install the latest page.")
        else:
            with fetch.open(f"{base}/records", timeout=15) as response:
                page = response.read().decode("utf-8")
            if (
                "Choose a visit location" not in page
                or 'href="/records/example"' not in page
            ):
                raise RuntimeError(
                    "The planner files in this folder are incomplete. Run Install-and-open.cmd again."
                )
            with fetch.open(f"{base}/records/example", timeout=15) as response:
                url = response.geturl()
                page = response.read().decode("utf-8")
            if not (url == f"{base}/visits" or 'value="auto"' in page):
                raise RuntimeError(
                    "The selected example did not open an available assignment form. Restart the launcher to select again."
                )
        screen = "inspection desk" if inspection else "planner"
        print(f"Project folder: {ROOT}\nVerified {screen}: {url}", flush=True)
        print("Keep this window open. Press Ctrl+C to stop.\n", flush=True)
        webbrowser.open_new_tab(url)
        while worker.is_alive():
            worker.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    serve(inspection="--inspection" in sys.argv[1:])
