"""Server-Sent Events (SSE) real-time stream endpoint."""
import queue
from flask import Blueprint, Response, request, stream_with_context
import jwt

from extensions import db
from models import Household, User
from services.auth_service import decode_access_token
from services.realtime_service import broker

stream_bp = Blueprint("stream", __name__, url_prefix="/api")


def _resolve_stream_user():
    token = request.args.get("token", "").strip()
    if not token:
        auth = request.headers.get("Authorization", "").strip()
        if auth.lower().startswith("bearer "):
            token = auth.split(None, 1)[1].strip()
    if not token:
        return None
    try:
        payload = decode_access_token(token)
        user = db.session.get(User, int(payload["sub"]))
        return user if user and user.is_active else None
    except (jwt.InvalidTokenError, KeyError, ValueError):
        return None


@stream_bp.get("/stream")
def sse_stream():
    user = _resolve_stream_user()
    household_ids = []
    if user and user.role_code == "household_head":
        household_ids = [h.id for h in Household.query.filter_by(head_user_id=user.id).all()]

    def generate():
        sub = broker.subscribe(user=user, household_ids=household_ids)
        try:
            yield "event: connected\ndata: {\"ok\": true}\n\n"
            while True:
                try:
                    msg = sub.q.get(timeout=20)
                    yield msg
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            broker.unsubscribe(sub)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
