"""Application factory and entrypoint for Kivu Alerte Incendie."""
import logging
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, send_from_directory

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import Config  # noqa: E402
from extensions import cors, db  # noqa: E402
from routes import register_blueprints  # noqa: E402
from seed import seed_base_data, seed_demo_data  # noqa: E402
from services.auth_service import load_current_user  # noqa: E402


def _configure_logging(app: Flask):
    level_name = app.config.get("LOG_LEVEL", "INFO")
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _ensure_sqlite_dir(uri: str):
    prefix = "sqlite:///"
    if uri.startswith(prefix) and not uri.endswith(":memory:"):
        db_path = Path(uri[len(prefix):])
        db_path.parent.mkdir(parents=True, exist_ok=True)


def create_app(config_object=Config) -> Flask:
    """Create and configure the Flask application."""
    frontend_dir = BACKEND_DIR.parent / "frontend"
    app = Flask(
        __name__,
        static_folder=str(frontend_dir),
        static_url_path="",
    )
    app.config.from_object(config_object)

    _configure_logging(app)
    _ensure_sqlite_dir(app.config["SQLALCHEMY_DATABASE_URI"])

    db.init_app(app)
    cors.init_app(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})

    app.before_request(load_current_user)
    register_blueprints(app)

    @app.get("/")
    def serve_frontend():
        return send_from_directory(app.static_folder, "index.html")

    @app.errorhandler(404)
    def not_found(_err):
        return jsonify({"erreur": "Ressource introuvable.", "cle": "non_trouve"}), 404

    @app.errorhandler(405)
    def method_not_allowed(_err):
        return jsonify({"erreur": "Méthode non autorisée.", "cle": "methode_invalide"}), 405

    with app.app_context():
        db.create_all()
        seed_base_data()
        if app.config.get("SEED_DEMO_DATA"):
            seed_demo_data()

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "1") == "1"
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=debug_mode)
