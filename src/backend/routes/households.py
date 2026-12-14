"""Household management, household head dashboard, and safety guidance routes."""
from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import Alert, Household, Quartier, Sensor, SensorReading, User
from services.alert_service import create_household_manual_alert, serialize_alert_for_role
from services.auth_service import require_roles

households_bp = Blueprint("households", __name__, url_prefix="/api")

SAFETY_GUIDANCE = {
    "fr": {
        "prevention": [
            "Débranchez les appareils électriques non utilisés et évitez les multiprises surchargées.",
            "Gardez les bouteilles de gaz, braseros (mbabula) et carburants loin des matériaux inflammables.",
            "Ne laissez jamais de bougies ou de feux de cuisson sans surveillance.",
            "Identifiez deux issues de sortie dégagées pour chaque pièce du logement.",
        ],
        "evacuation": [
            "Alertez immédiatement les occupants et sortez sans perdre de temps à récupérer des biens.",
            "Baissez-vous près du sol si la pièce est enfumée et couvrez-vous le nez et la bouche avec un tissu humide.",
            "Touchez les portes avec le dos de la main avant de les ouvrir; si elles sont chaudes, cherchez une autre sortie.",
            "Rejoignez un point de rassemblement sûr à l'extérieur et alertez les secours et le chef de quartier.",
        ],
    },
    "sw": {
        "prevention": [
            "Chomoa vifaa vya umeme visivyotumika na epuka kuzidisha nyaya za umeme.",
            "Weka mitungi ya gesi, jiko la mkaa (mbabula) na mafuta mbali na vitu vinavyoshika moto haraka.",
            "Usiache mishumaa au moto wa kupikia bila uangalizi.",
            "Tambua njia mbili za kutokea zilizo wazi kwa kila chumba cha nyumba.",
        ],
        "evacuation": [
            "Wajulishe watu wote mara moja na mtoke nje bila kupoteza muda kuchukua mali.",
            "Inama karibu na sakafu kama kuna moshi mwingi na funika pua na mdomo kwa kitambaa chenye unyevu.",
            "Gusa milango kwa mgongo wa mkono kabla ya kuifungua; kama ni ya moto, tumia njia nyingine.",
            "Kusanyika mahali salama nje na piga simu kwa waokoaji na mkuu wa mtaa.",
        ],
    },
}


@households_bp.get("/safety-guidance")
def get_safety_guidance():
    lang = request.args.get("lang")
    if lang and lang.lower() in SAFETY_GUIDANCE:
        return jsonify(SAFETY_GUIDANCE[lang.lower()])
    return jsonify(SAFETY_GUIDANCE)


@households_bp.get("/households")
@require_roles("admin", "firefighter", "neighborhood_chief")
def list_households():
    user = g.current_user
    query = Household.query
    if user.role_code == "neighborhood_chief":
        query = query.filter(Household.quartier_id == user.quartier_id)
    households = query.order_by(Household.id.desc()).all()
    return jsonify([h.to_dict(include_private=True) for h in households])


@households_bp.post("/households")
@require_roles("admin")
def create_household():
    data = request.get_json(silent=True) or {}
    quartier_id = data.get("quartier_id")
    quartier = db.session.get(Quartier, quartier_id) if isinstance(quartier_id, int) else None
    if quartier is None:
        return jsonify({"erreur": "Quartier introuvable.", "cle": "quartier_introuvable"}), 404

    code = str(data.get("code") or "").strip().upper()
    address_label = str(data.get("address_label") or "").strip()
    contact_phone = str(data.get("contact_phone") or "").strip()
    if not code or not address_label or not contact_phone:
        return jsonify({
            "erreur": "Code, adresse et téléphone de contact sont requis.",
            "cle": "champs_requis",
        }), 400

    head_user_id = data.get("head_user_id")
    if head_user_id is not None:
        head = db.session.get(User, head_user_id) if isinstance(head_user_id, int) else None
        if head is None:
            return jsonify({"erreur": "Chef de ménage introuvable.", "cle": "utilisateur_introuvable"}), 404

    hh = Household(
        head_user_id=head_user_id,
        quartier_id=quartier.id,
        code=code[:32],
        address_label=address_label[:200],
        contact_phone=contact_phone[:32],
        occupants_count=max(1, int(data.get("occupants_count", 1))),
        latitude=data.get("latitude", quartier.latitude),
        longitude=data.get("longitude", quartier.longitude),
        is_verified=bool(data.get("is_verified", True)),
    )
    db.session.add(hh)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"erreur": "Code ménage déjà existant.", "cle": "conflit_menage"}), 409

    return jsonify(hh.to_dict(include_private=True)), 201


@households_bp.patch("/households/<int:household_id>")
@require_roles("admin", "household_head")
def update_household(household_id):
    hh = db.session.get(Household, household_id)
    if hh is None:
        return jsonify({"erreur": "Ménage introuvable.", "cle": "menage_introuvable"}), 404

    if g.current_user.role_code == "household_head" and hh.head_user_id != g.current_user.id:
        return jsonify({"erreur": "Accès refusé.", "cle": "acces_refuse"}), 403

    data = request.get_json(silent=True) or {}
    if "address_label" in data and str(data["address_label"]).strip():
        hh.address_label = str(data["address_label"]).strip()[:200]
    if "contact_phone" in data and str(data["contact_phone"]).strip():
        hh.contact_phone = str(data["contact_phone"]).strip()[:32]
    if "occupants_count" in data:
        hh.occupants_count = max(1, int(data["occupants_count"]))

    if g.current_user.role_code == "admin":
        if "is_verified" in data:
            hh.is_verified = bool(data["is_verified"])
        if "head_user_id" in data:
            hh.head_user_id = data["head_user_id"]
        if "quartier_id" in data:
            q = db.session.get(Quartier, data["quartier_id"])
            if q is None:
                return jsonify({"erreur": "Quartier introuvable.", "cle": "quartier_introuvable"}), 404
            hh.quartier_id = q.id

    db.session.commit()
    return jsonify(hh.to_dict(include_private=True))


@households_bp.get("/households/me")
@require_roles("household_head")
def my_household():
    hh = Household.query.filter_by(head_user_id=g.current_user.id).first()
    if hh is None:
        return jsonify({"household": None, "sensors": [], "alerts": []})

    sensors = Sensor.query.filter_by(household_id=hh.id).all()
    sensor_payloads = []
    for s in sensors:
        latest = (
            SensorReading.query.filter_by(sensor_id=s.id)
            .order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc())
            .first()
        )
        sensor_payloads.append({
            "id": s.id,
            "device_id": s.device_id,
            "status": s.status,
            "smoke_threshold": s.smoke_threshold,
            "temp_threshold": s.temp_threshold,
            "gas_threshold": s.gas_threshold,
            "consecutive_required": s.consecutive_required,
            "last_seen_at": s.last_seen_at.isoformat() if s.last_seen_at else None,
            "latest_reading": {
                "temperature": latest.temperature,
                "smoke_level": latest.smoke_level,
                "gas_level": latest.gas_level,
                "risk_level": latest.risk_level,
                "recorded_at": latest.recorded_at.isoformat(),
            }
            if latest
            else None,
        })

    alerts = (
        Alert.query.filter_by(household_id=hh.id)
        .order_by(Alert.debut.desc())
        .limit(20)
        .all()
    )
    return jsonify({
        "household": hh.to_dict(include_private=True),
        "sensors": sensor_payloads,
        "alerts": [
            serialize_alert_for_role(a, "household_head", g.current_user.id) for a in alerts
        ],
    })


@households_bp.post("/households/me/alerts")
@require_roles("household_head")
def create_my_household_alert():
    hh = Household.query.filter_by(head_user_id=g.current_user.id).first()
    if hh is None:
        return jsonify({
            "erreur": "Aucun ménage n'est associé à ce compte.",
            "cle": "menage_introuvable",
        }), 404

    data = request.get_json(silent=True) or {}
    gravite = data.get("gravite", "grave")
    if gravite not in current_app.config["GRAVITES"]:
        return jsonify({"erreur": "Gravité invalide.", "cle": "gravite_invalide"}), 400
    description = str(data.get("description") or "Signalement manuel du chef de ménage.").strip()

    alert = create_household_manual_alert(hh, g.current_user.id, gravite, description)
    return jsonify(serialize_alert_for_role(alert, "household_head", g.current_user.id)), 201
