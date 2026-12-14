"""Centralized notification service with internal inbox + pluggable SMS simulation."""
import logging
from typing import Optional

from extensions import db
from models import Alert, Household, Notification, Quartier, Role, User
from services.realtime_service import broker

logger = logging.getLogger(__name__)


class SMSGatewayAdapter:
    """Adapter interface allowing drop-in replacement with a real SMS provider."""

    def send_sms(self, phone: str, message: str) -> tuple[bool, str]:
        raise NotImplementedError


class SimulatedSMSAdapter(SMSGatewayAdapter):
    """Hackathon SMS simulator logging simulated deliveries without external calls."""

    def send_sms(self, phone: str, message: str) -> tuple[bool, str]:
        logger.info("[SMS-SIM] To=%s | %s", mask_phone(phone), message)
        return True, "sent_simulated"


sms_adapter = SimulatedSMSAdapter()


def mask_phone(phone: Optional[str]) -> str:
    if not phone:
        return "N/A"
    cleaned = str(phone).strip()
    if len(cleaned) <= 4:
        return "****"
    return "*" * (len(cleaned) - 4) + cleaned[-4:]


def _create_notification(
    *,
    alert_id: Optional[int],
    recipient_user: Optional[User],
    recipient_role: str,
    channel: str,
    contact: Optional[str],
    title: str,
    message: str,
    delivery_status: str,
) -> Notification:
    notif = Notification(
        alert_id=alert_id,
        recipient_user_id=recipient_user.id if recipient_user else None,
        recipient_role=recipient_role,
        channel=channel,
        recipient_contact_masked=mask_phone(contact) if channel == "sms_sim" else None,
        title=title[:160],
        message=message,
        delivery_status=delivery_status,
    )
    db.session.add(notif)
    return notif


def dispatch_alert_notifications(alert: Alert, event_label: str = "Alerte incendie critique"):
    """Notify firefighters, affected household head, and neighborhood chief."""
    quartier = alert.quartier or db.session.get(Quartier, alert.quartier_id)
    quartier_nom = quartier.nom if quartier else "Bukavu"
    commune_nom = quartier.commune if quartier else ""
    household = db.session.get(Household, alert.household_id) if alert.household_id else None

    title = f"{event_label} — {quartier_nom} ({commune_nom})"
    base_msg = (
        f"Alerte #{alert.id} [{alert.source.upper()}] à {quartier_nom} ({commune_nom}). "
        f"Statut: {alert.status}. {alert.description}"
    ).strip()

    created = []

    # 1. Notify all active firefighters (internal + simulated SMS)
    ff_role = Role.query.filter_by(code="firefighter").first()
    if ff_role:
        firefighters = User.query.filter_by(role_id=ff_role.id, is_active=True).all()
        for ff in firefighters:
            ff_msg = base_msg
            if household:
                ff_msg += f" | Ménage: {household.address_label} ({household.contact_phone})"
            created.append(
                _create_notification(
                    alert_id=alert.id,
                    recipient_user=ff,
                    recipient_role="firefighter",
                    channel="internal",
                    contact=ff.phone,
                    title=title,
                    message=ff_msg,
                    delivery_status="sent_simulated",
                )
            )
            if ff.phone:
                ok, status = sms_adapter.send_sms(ff.phone, ff_msg)
                created.append(
                    _create_notification(
                        alert_id=alert.id,
                        recipient_user=ff,
                        recipient_role="firefighter",
                        channel="sms_sim",
                        contact=ff.phone,
                        title=title,
                        message=ff_msg,
                        delivery_status=status if ok else "failed",
                    )
                )

    # 2. Notify affected household head (if alert is tied to a household)
    if household:
        head = db.session.get(User, household.head_user_id) if household.head_user_id else None
        hh_msg = (
            f"URGENT: Détection incendie signalée pour votre ménage ({household.address_label}). "
            f"Évacuez prudemment et suivez les consignes de sécurité."
        )
        if head and head.is_active:
            created.append(
                _create_notification(
                    alert_id=alert.id,
                    recipient_user=head,
                    recipient_role="household_head",
                    channel="internal",
                    contact=household.contact_phone,
                    title=title,
                    message=hh_msg,
                    delivery_status="sent_simulated",
                )
            )
        if household.contact_phone:
            ok, status = sms_adapter.send_sms(household.contact_phone, hh_msg)
            created.append(
                _create_notification(
                    alert_id=alert.id,
                    recipient_user=head,
                    recipient_role="household_head",
                    channel="sms_sim",
                    contact=household.contact_phone,
                    title=title,
                    message=hh_msg,
                    delivery_status=status if ok else "failed",
                )
            )

    # 3. Notify neighborhood chief(s) assigned to this quartier
    chief_role = Role.query.filter_by(code="neighborhood_chief").first()
    if chief_role:
        chiefs = User.query.filter_by(
            role_id=chief_role.id, quartier_id=alert.quartier_id, is_active=True
        ).all()
        for chief in chiefs:
            chief_msg = f"Alerte dans votre quartier ({quartier_nom}). "
            if household:
                chief_msg += f"Ménage: {household.address_label}, Tél: {household.contact_phone}."
            else:
                chief_msg += f"Détails: {alert.description or 'Signalement citoyen.'}"
            created.append(
                _create_notification(
                    alert_id=alert.id,
                    recipient_user=chief,
                    recipient_role="neighborhood_chief",
                    channel="internal",
                    contact=chief.phone,
                    title=title,
                    message=chief_msg,
                    delivery_status="sent_simulated",
                )
            )
            if chief.phone:
                ok, status = sms_adapter.send_sms(chief.phone, chief_msg)
                created.append(
                    _create_notification(
                        alert_id=alert.id,
                        recipient_user=chief,
                        recipient_role="neighborhood_chief",
                        channel="sms_sim",
                        contact=chief.phone,
                        title=title,
                        message=chief_msg,
                        delivery_status=status if ok else "failed",
                    )
                )

    db.session.flush()

    broker.publish(
        "notification_created",
        {"alert_id": alert.id, "title": title, "quartier_id": alert.quartier_id},
        scope={
            "roles": {"admin", "firefighter", "neighborhood_chief", "household_head"},
            "quartier_id": alert.quartier_id,
            "household_id": alert.household_id,
            "user_id": household.head_user_id if household else None,
        },
    )
    return created


def notification_to_dict(n: Notification) -> dict:
    return {
        "id": n.id,
        "alert_id": n.alert_id,
        "recipient_user_id": n.recipient_user_id,
        "recipient_role": n.recipient_role,
        "channel": n.channel,
        "recipient_contact_masked": n.recipient_contact_masked,
        "title": n.title,
        "message": n.message,
        "delivery_status": n.delivery_status,
        "read_at": n.read_at.isoformat() if n.read_at else None,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }
