"""Notification inbox and delivery audit log routes."""
from flask import Blueprint, g, jsonify, request

from extensions import db
from models import Notification, utcnow
from services.auth_service import require_auth
from services.notification_service import notification_to_dict

notifications_bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")


@notifications_bp.get("")
@require_auth
def list_notifications():
    user = g.current_user
    show_all = request.args.get("all") == "1" and user.role_code == "admin"

    query = Notification.query
    if not show_all:
        query = query.filter(Notification.recipient_user_id == user.id)

    channel = request.args.get("channel")
    if channel:
        query = query.filter(Notification.channel == channel)

    items = query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(100).all()
    return jsonify([notification_to_dict(n) for n in items])


@notifications_bp.patch("/<int:notification_id>/read")
@require_auth
def mark_read(notification_id):
    notif = db.session.get(Notification, notification_id)
    if notif is None:
        return jsonify({"erreur": "Notification introuvable.", "cle": "non_trouve"}), 404
    if notif.recipient_user_id != g.current_user.id and g.current_user.role_code != "admin":
        return jsonify({"erreur": "Accès refusé.", "cle": "acces_refuse"}), 403

    if notif.read_at is None:
        notif.read_at = utcnow()
        db.session.commit()
    return jsonify(notification_to_dict(notif))


@notifications_bp.post("/read-all")
@require_auth
def mark_all_read():
    now = utcnow()
    Notification.query.filter(
        Notification.recipient_user_id == g.current_user.id,
        Notification.read_at.is_(None),
    ).update({"read_at": now})
    db.session.commit()
    return jsonify({"ok": True})
