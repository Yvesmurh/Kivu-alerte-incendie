"""Backward-compatible public & citizen fire-reporting API routes."""
import json
from collections import defaultdict
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import Alert, AlertEvent, CitizenReport, Commune, Quartier, Vote, utcnow
from services.alert_service import ensure_incident_and_intervention, publish_alert_realtime
from services.notification_service import dispatch_alert_notifications

public_bp = Blueprint("public", __name__, url_prefix="/api")

ERREURS = {
    "appareil_inconnu": "Appareil non reconnu. Recharge la page.",
    "quartier_introuvable": "Quartier introuvable.",
    "gravite_invalide": "Gravité invalide.",
    "trop_alertes": "Trop d'alertes en peu de temps. Réessaie plus tard.",
    "alerte_existante": "Une alerte est déjà active dans ce quartier. Ouvre-la et confirme-la.",
    "alerte_introuvable": "Alerte introuvable.",
    "deja_clos": "Cet incendie est déjà clos.",
    "propre_alerte": "Tu ne peux pas confirmer ta propre alerte.",
    "deja_confirme": "Tu as déjà confirmé cette alerte.",
    "trop_votes": "Trop d'actions en peu de temps. Réessaie plus tard.",
    "non_confirmee": "Cette alerte n'est pas confirmée : elle expirera seule si personne ne la confirme.",
    "deja_eteint": "Tu as déjà signalé l'extinction.",
}


def erreur(cle: str, code: int):
    return jsonify({"erreur": ERREURS[cle], "cle": cle}), code


def appareil_courant():
    appareil = request.headers.get("X-Appareil", "").strip()
    if 10 <= len(appareil) <= 64:
        return appareil
    if getattr(g, "current_user", None) is not None:
        return f"user-{g.current_user.id}"
    return None


def _vote_counts_for_alerts(alert_ids):
    counts = defaultdict(lambda: {"confirmer": 0, "eteint": 0})
    if not alert_ids:
        return counts
    rows = (
        db.session.query(Vote.alerte_id, Vote.type, func.count(Vote.id))
        .filter(Vote.alerte_id.in_(alert_ids))
        .group_by(Vote.alerte_id, Vote.type)
        .all()
    )
    for alerte_id, vote_type, total in rows:
        counts[alerte_id][vote_type] = total
    return counts


def _user_votes_for_alerts(alert_ids, appareil):
    voted = set()
    if not alert_ids or appareil is None:
        return voted
    rows = (
        db.session.query(Vote.alerte_id, Vote.type)
        .filter(Vote.alerte_id.in_(alert_ids), Vote.appareil == appareil)
        .all()
    )
    for alerte_id, vote_type in rows:
        voted.add((alerte_id, vote_type))
    return voted


def compter_votes(alerte_id: int, type_vote: str) -> int:
    return Vote.query.filter_by(alerte_id=alerte_id, type=type_vote).count()


def a_vote(alerte_id: int, appareil, type_vote: str) -> bool:
    if appareil is None:
        return False
    return (
        Vote.query.filter_by(alerte_id=alerte_id, appareil=appareil, type=type_vote).first()
        is not None
    )


def trop_de_votes(appareil: str) -> bool:
    depuis = utcnow() - timedelta(hours=1)
    nombre = Vote.query.filter(Vote.appareil == appareil, Vote.created_at >= depuis).count()
    return nombre >= current_app.config["MAX_VOTES_PAR_HEURE"]


def statut_legacy(alerte: Alert, confirmations_count: int) -> str:
    if alerte.fin is not None:
        return "eteint"
    if (
        alerte.status in {"confirmed", "intervention_in_progress"}
        or confirmations_count >= current_app.config["CONFIRMATIONS_REQUISES"]
    ):
        return "confirme"
    return "signale"


def alerte_en_json(a: Alert, appareil=None, counts_map=None, user_votes=None):
    quartier = a.quartier or db.session.get(Quartier, a.quartier_id)
    if counts_map is not None:
        confirmations = counts_map[a.id]["confirmer"]
        extinctions = counts_map[a.id]["eteint"]
    else:
        confirmations = compter_votes(a.id, "confirmer")
        extinctions = compter_votes(a.id, "eteint")

    if user_votes is not None:
        deja_confirme = (a.id, "confirmer") in user_votes
        deja_eteint = (a.id, "eteint") in user_votes
    else:
        deja_confirme = a_vote(a.id, appareil, "confirmer")
        deja_eteint = a_vote(a.id, appareil, "eteint")

    # Public serialization never includes private household address/phone/owner details.
    return {
        "id": a.id,
        "quartier_id": a.quartier_id,
        "quartier": quartier.nom,
        "commune": quartier.commune,
        "latitude": a.latitude if a.latitude is not None else quartier.latitude,
        "longitude": a.longitude if a.longitude is not None else quartier.longitude,
        "gravite": a.gravite,
        "description": a.description,
        "source": a.source,
        "status": a.status,
        "statut": statut_legacy(a, confirmations),
        "confirmations": confirmations,
        "confirmations_requises": current_app.config["CONFIRMATIONS_REQUISES"],
        "extinctions": extinctions,
        "extinctions_requises": current_app.config["EXTINCTIONS_REQUISES"],
        "mienne": appareil is not None and a.appareil == appareil,
        "deja_confirme": deja_confirme,
        "deja_eteint": deja_eteint,
        "debut": a.debut.isoformat(),
        "fin": a.fin.isoformat() if a.fin else None,
    }


def evenements_de(a: Alert):
    """Chronological alert timeline compatible with the existing 'Le direct' UI."""
    evenements = [{
        "type": "signale",
        "date": a.debut.isoformat(),
        "gravite": a.gravite,
        "description": a.description,
    }]
    votes = Vote.query.filter_by(alerte_id=a.id).order_by(Vote.created_at).all()
    for v in votes:
        type_evenement = "confirmation" if v.type == "confirmer" else "extinction"
        evenements.append({"type": type_evenement, "date": v.created_at.isoformat()})
    if a.fin:
        evenements.append({"type": "fin_" + (a.motif_fin or "eteint"), "date": a.fin.isoformat()})
    return evenements


def nettoyer_alertes():
    """Auto-expire stale citizen alerts without N+1 vote queries."""
    maintenant_ = utcnow()
    actives = Alert.query.filter_by(fin=None).all()
    if not actives:
        return

    counts = _vote_counts_for_alerts([a.id for a in actives])
    req_conf = current_app.config["CONFIRMATIONS_REQUISES"]
    lim_non_conf = timedelta(minutes=current_app.config["EXPIRATION_NON_CONFIRMEE_MIN"])
    lim_conf = timedelta(hours=current_app.config["EXPIRATION_CONFIRMEE_H"])

    modifie = False
    for a in actives:
        if a.source == "sensor" and a.status in {"confirmed", "intervention_in_progress"}:
            continue
        age = maintenant_ - a.debut
        confirmee = (
            a.status in {"confirmed", "intervention_in_progress"}
            or counts[a.id]["confirmer"] >= req_conf
        )
        limite = lim_conf if confirmee else lim_non_conf
        if age > limite:
            a.fin = maintenant_
            a.motif_fin = "expire"
            if a.status in {"new", "under_verification"}:
                a.status = "false_alarm"
            else:
                a.status = "resolved"
            modifie = True

    if modifie:
        db.session.commit()


@public_bp.get("/health")
def health():
    return jsonify({"status": "ok"})


@public_bp.get("/quartiers")
def liste_quartiers():
    quartiers = (
        Quartier.query.join(Commune)
        .order_by(Commune.nom, Quartier.nom)
        .all()
    )
    return jsonify([
        {
            "id": q.id,
            "nom": q.nom,
            "commune": q.commune,
            "latitude": q.latitude,
            "longitude": q.longitude,
        }
        for q in quartiers
    ])


@public_bp.post("/alertes")
def creer_alerte():
    appareil = appareil_courant()
    if appareil is None:
        return erreur("appareil_inconnu", 400)

    data = request.get_json(silent=True) or {}
    quartier_id = data.get("quartier_id")
    quartier = db.session.get(Quartier, quartier_id) if isinstance(quartier_id, int) else None
    gravite = data.get("gravite")

    if quartier is None:
        return erreur("quartier_introuvable", 404)
    if gravite not in current_app.config["GRAVITES"]:
        return erreur("gravite_invalide", 400)

    nettoyer_alertes()

    depuis = utcnow() - timedelta(hours=1)
    recentes = Alert.query.filter(
        Alert.appareil == appareil, Alert.debut >= depuis
    ).count()
    if recentes >= current_app.config["MAX_ALERTES_PAR_HEURE"]:
        return erreur("trop_alertes", 429)

    if Alert.query.filter_by(quartier_id=quartier.id, source="citizen", fin=None).first():
        return erreur("alerte_existante", 409)

    description = str(data.get("description") or "").strip()[:300]
    current_user = getattr(g, "current_user", None)

    alerte = Alert(
        quartier_id=quartier.id,
        created_by_user_id=current_user.id if current_user else None,
        appareil=appareil,
        source="citizen",
        status="new",
        gravite=gravite,
        description=description,
        latitude=quartier.latitude,
        longitude=quartier.longitude,
    )
    db.session.add(alerte)
    db.session.flush()

    db.session.add(
        CitizenReport(
            alert_id=alerte.id,
            user_id=current_user.id if current_user else None,
            appareil=appareil,
            quartier_id=quartier.id,
            gravite=gravite,
            description=description,
        )
    )
    db.session.add(
        AlertEvent(
            alert_id=alerte.id,
            actor_user_id=current_user.id if current_user else None,
            event_type="citizen_reported",
            payload_json=json.dumps({"gravite": gravite}),
        )
    )
    db.session.commit()
    publish_alert_realtime(alerte, "alert_created")
    return jsonify(alerte_en_json(alerte, appareil)), 201


@public_bp.get("/alertes/actives")
def alertes_actives():
    nettoyer_alertes()
    appareil = appareil_courant()
    alertes = Alert.query.filter_by(fin=None).order_by(Alert.debut.desc()).all()
    ids = [a.id for a in alertes]
    counts_map = _vote_counts_for_alerts(ids)
    user_votes = _user_votes_for_alerts(ids, appareil)
    return jsonify([alerte_en_json(a, appareil, counts_map, user_votes) for a in alertes])


@public_bp.get("/alertes/<int:alerte_id>")
def detail_alerte(alerte_id):
    alerte = db.session.get(Alert, alerte_id)
    if alerte is None:
        return erreur("alerte_introuvable", 404)
    donnees = alerte_en_json(alerte, appareil_courant())
    donnees["evenements"] = evenements_de(alerte)
    return jsonify(donnees)


@public_bp.post("/alertes/<int:alerte_id>/confirmer")
def confirmer_alerte(alerte_id):
    appareil = appareil_courant()
    if appareil is None:
        return erreur("appareil_inconnu", 400)

    alerte = db.session.get(Alert, alerte_id)
    if alerte is None:
        return erreur("alerte_introuvable", 404)
    if alerte.fin:
        return erreur("deja_clos", 400)
    if alerte.appareil and alerte.appareil == appareil:
        return erreur("propre_alerte", 403)
    if a_vote(alerte.id, appareil, "confirmer"):
        return erreur("deja_confirme", 409)
    if trop_de_votes(appareil):
        return erreur("trop_votes", 429)

    current_user = getattr(g, "current_user", None)
    db.session.add(
        Vote(
            alerte_id=alerte.id,
            user_id=current_user.id if current_user else None,
            appareil=appareil,
            type="confirmer",
        )
    )
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        return erreur("deja_confirme", 409)

    if (
        compter_votes(alerte.id, "confirmer") >= current_app.config["CONFIRMATIONS_REQUISES"]
        and alerte.status in {"new", "under_verification"}
    ):
        alerte.status = "confirmed"
        ensure_incident_and_intervention(alerte)
        dispatch_alert_notifications(alerte, event_label="Alerte citoyenne confirmée")

    db.session.add(
        AlertEvent(
            alert_id=alerte.id,
            actor_user_id=current_user.id if current_user else None,
            event_type="citizen_confirmed",
        )
    )
    db.session.commit()
    publish_alert_realtime(alerte, "alert_updated")
    return jsonify(alerte_en_json(alerte, appareil))


@public_bp.patch("/alertes/<int:alerte_id>/eteint")
def eteindre_alerte(alerte_id):
    appareil = appareil_courant()
    if appareil is None:
        return erreur("appareil_inconnu", 400)

    alerte = db.session.get(Alert, alerte_id)
    if alerte is None:
        return erreur("alerte_introuvable", 404)
    if alerte.fin:
        return erreur("deja_clos", 400)

    confirmee = (
        alerte.status in {"confirmed", "intervention_in_progress"}
        or compter_votes(alerte.id, "confirmer") >= current_app.config["CONFIRMATIONS_REQUISES"]
    )
    current_user = getattr(g, "current_user", None)

    if alerte.appareil and alerte.appareil == appareil and not confirmee:
        alerte.fin = utcnow()
        alerte.motif_fin = "annule"
        alerte.status = "false_alarm"
        db.session.add(
            AlertEvent(
                alert_id=alerte.id,
                actor_user_id=current_user.id if current_user else None,
                event_type="citizen_cancelled",
            )
        )
        db.session.commit()
        return jsonify(alerte_en_json(alerte, appareil))

    if not confirmee:
        return erreur("non_confirmee", 403)
    if a_vote(alerte.id, appareil, "eteint"):
        return erreur("deja_eteint", 409)
    if trop_de_votes(appareil):
        return erreur("trop_votes", 429)

    db.session.add(
        Vote(
            alerte_id=alerte.id,
            user_id=current_user.id if current_user else None,
            appareil=appareil,
            type="eteint",
        )
    )
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        return erreur("deja_eteint", 409)

    if compter_votes(alerte.id, "eteint") >= current_app.config["EXTINCTIONS_REQUISES"]:
        alerte.fin = utcnow()
        alerte.motif_fin = "eteint"
        alerte.status = "resolved"

    db.session.commit()
    return jsonify(alerte_en_json(alerte, appareil))


@public_bp.get("/stats")
def statistiques():
    nettoyer_alertes()
    alertes = Alert.query.all()
    counts_map = _vote_counts_for_alerts([a.id for a in alertes])
    req_conf = current_app.config["CONFIRMATIONS_REQUISES"]

    confirmees = [
        a
        for a in alertes
        if a.status in {"confirmed", "intervention_in_progress", "resolved"}
        or counts_map[a.id]["confirmer"] >= req_conf
    ]
    durees = [
        (a.fin - a.debut).total_seconds() / 60
        for a in confirmees
        if a.fin is not None and a.motif_fin in {"eteint", "resolved"}
    ]

    quartiers = Quartier.query.order_by(Quartier.nom).all()
    par_quartier_map = defaultdict(int)
    par_gravite_map = defaultdict(int)
    for a in confirmees:
        par_quartier_map[a.quartier_id] += 1
        par_gravite_map[a.gravite] += 1

    return jsonify({
        "total": len(confirmees),
        "en_cours": sum(1 for a in alertes if a.fin is None),
        "duree_moyenne_minutes": round(sum(durees) / len(durees)) if durees else None,
        "par_quartier": [{"nom": q.nom, "total": par_quartier_map[q.id]} for q in quartiers],
        "par_gravite": [
            {"gravite": g_val, "total": par_gravite_map[g_val]}
            for g_val in current_app.config["GRAVITES"]
        ],
    })
