from __future__ import annotations

import os

APP_VERSION = "1.1.0"


def create():
    """Build the app with this file's version applied."""
    from app import create_app

    application = create_app()
    # Config is a class attribute read by the factory; set the instance value so
    # this file is the single source of truth rather than app/config.py.
    application.config["APP_VERSION"] = APP_VERSION
    return application


app = create()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("DOCS_HOST", "0.0.0.0"),
        port=int(os.environ.get("DOCS_PORT", "8080")),
        debug=os.environ.get("DOCS_DEBUG", "0") == "1",
    )
