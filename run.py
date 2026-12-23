"""Run the development server: python run.py"""

from app import create_app

app = create_app()

if __name__ == "__main__":
    import os

    app.run(
        host=os.environ.get("DOCS_HOST", "0.0.0.0"),
        port=int(os.environ.get("DOCS_PORT", "8080")),
        debug=os.environ.get("DOCS_DEBUG", "0") == "1",
    )
