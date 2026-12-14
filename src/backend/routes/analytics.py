"""Data intelligence and filtered analytics routes."""
from flask import Blueprint, jsonify, request

from services.analytics_service import compute_analytics_overview
from services.auth_service import require_roles

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api/analytics")


@analytics_bp.get("/overview")
@require_roles("admin", "firefighter")
def analytics_overview():
    filters = {
        "date_from": request.args.get("date_from"),
        "date_to": request.args.get("date_to"),
        "commune_id": request.args.get("commune_id", type=int),
        "quartier_id": request.args.get("quartier_id", type=int),
        "status": request.args.get("status") or None,
        "source": request.args.get("source") or None,
    }
    return jsonify(compute_analytics_overview(filters))
