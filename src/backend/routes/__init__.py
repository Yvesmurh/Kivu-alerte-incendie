"""Blueprint registration for the Flask application."""
from routes.admin import admin_bp
from routes.alerts import alerts_bp
from routes.analytics import analytics_bp
from routes.auth import auth_bp
from routes.households import households_bp
from routes.interventions import interventions_bp
from routes.notifications import notifications_bp
from routes.public import public_bp
from routes.sensors import sensors_bp
from routes.stream import stream_bp


def register_blueprints(app):
    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(households_bp)
    app.register_blueprint(sensors_bp)
    app.register_blueprint(alerts_bp)
    app.register_blueprint(interventions_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(stream_bp)
