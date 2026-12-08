"""Disposable named station for browser checks. No sender, detector or capture worker runs."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from src.backend.app import create_app
from src.backend.live_routes import install_live
from src.backend.notifications import install_settings
from src.backend.store import create_account, database, initialize

home = Path(sys.argv[1])
initialize(home)
with database(home) as db:
    create_account(db, "reviewer", os.environ.pop("WG_BROWSER_TEST_PASSWORD"), "admin")
app = create_app(home)
app.config.update(REAL_MODEL=True, DETECTOR=SimpleNamespace(names=["test animal"]))
install_live(app)
install_settings(app)
app.run(host="127.0.0.1", port=int(sys.argv[2]), use_reloader=False)
