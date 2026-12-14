"""In-process Server-Sent Events (SSE) broadcaster with role and scope filtering."""
import json
import queue
import threading
from dataclasses import dataclass
from typing import Optional


@dataclass
class Subscriber:
    user_id: Optional[int]
    role: str
    quartier_id: Optional[int]
    household_ids: set
    q: queue.Queue


class RealtimeBroker:
    """Thread-safe pub/sub broker for real-time dashboard updates."""

    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers: list[Subscriber] = []

    def subscribe(self, user=None, household_ids=None) -> Subscriber:
        sub = Subscriber(
            user_id=user.id if user else None,
            role=user.role_code if user else "citizen",
            quartier_id=user.quartier_id if user else None,
            household_ids=set(household_ids or []),
            q=queue.Queue(maxsize=100),
        )
        with self._lock:
            self._subscribers.append(sub)
        return sub

    def unsubscribe(self, sub: Subscriber):
        with self._lock:
            if sub in self._subscribers:
                self._subscribers.remove(sub)

    def _can_receive(self, sub: Subscriber, event_type: str, scope: dict) -> bool:
        if sub.role in {"admin", "firefighter"}:
            return True

        target_roles = scope.get("roles")
        if target_roles and sub.role not in target_roles:
            return False

        if sub.role == "neighborhood_chief":
            alert_quartier_id = scope.get("quartier_id")
            return alert_quartier_id is not None and sub.quartier_id == alert_quartier_id

        if sub.role == "household_head":
            target_user_id = scope.get("user_id")
            household_id = scope.get("household_id")
            if target_user_id and sub.user_id == target_user_id:
                return True
            if household_id and household_id in sub.household_ids:
                return True
            return scope.get("public", False)

        # Citizens only receive public-safe events
        return bool(scope.get("public", False))

    def publish(self, event_type: str, payload: dict, scope: Optional[dict] = None):
        scope = scope or {"public": True}
        message = f"event: {event_type}\ndata: {json.dumps(payload, default=str)}\n\n"
        with self._lock:
            subscribers = list(self._subscribers)

        for sub in subscribers:
            if not self._can_receive(sub, event_type, scope):
                continue
            try:
                sub.q.put_nowait(message)
            except queue.Full:
                # Drop oldest message so slow clients don't block broadcasters
                try:
                    sub.q.get_nowait()
                    sub.q.put_nowait(message)
                except queue.Empty:
                    pass


broker = RealtimeBroker()
