"""Data intelligence and coverage-aware analytics service."""
from collections import defaultdict
from datetime import datetime
from typing import Optional

from sqlalchemy import func

from extensions import db
from models import (
    Alert,
    Commune,
    Household,
    Incident,
    Intervention,
    Quartier,
    Sensor,
)


def _parse_iso_date(raw: Optional[str], end_of_day: bool = False) -> Optional[datetime]:
    if not raw:
        return None
    text = raw.strip()
    try:
        if len(text) == 10:
            dt = datetime.strptime(text, "%Y-%m-%d")
            if end_of_day:
                return dt.replace(hour=23, minute=59, second=59)
            return dt
        return datetime.fromisoformat(text.replace("Z", ""))
    except ValueError:
        return None


def compute_analytics_overview(filters: dict) -> dict:
    """Compute filtered fire intelligence metrics without conflating reports with underlying risk."""
    date_from = _parse_iso_date(filters.get("date_from"))
    date_to = _parse_iso_date(filters.get("date_to"), end_of_day=True)
    commune_id = filters.get("commune_id")
    quartier_id = filters.get("quartier_id")
    status = filters.get("status")
    source = filters.get("source")

    query = Alert.query.join(Quartier, Alert.quartier_id == Quartier.id)
    if date_from:
        query = query.filter(Alert.debut >= date_from)
    if date_to:
        query = query.filter(Alert.debut <= date_to)
    if commune_id:
        query = query.filter(Quartier.commune_id == commune_id)
    if quartier_id:
        query = query.filter(Alert.quartier_id == quartier_id)
    if status:
        query = query.filter(Alert.status == status)
    if source:
        query = query.filter(Alert.source == source)

    alerts = query.order_by(Alert.debut.desc()).all()
    alert_ids = [a.id for a in alerts]

    incidents_by_alert = {}
    interventions_by_alert = {}
    if alert_ids:
        for inc in Incident.query.filter(Incident.alert_id.in_(alert_ids)).all():
            incidents_by_alert[inc.alert_id] = inc
        for iv in Intervention.query.filter(Intervention.alert_id.in_(alert_ids)).all():
            interventions_by_alert[iv.alert_id] = iv

    confirmed_statuses = {"confirmed", "intervention_in_progress", "resolved"}
    total_reported = len(alerts)
    confirmed_incidents = sum(
        1 for a in alerts if a.id in incidents_by_alert or a.status in confirmed_statuses
    )
    false_alarms = sum(
        1 for a in alerts if a.status == "false_alarm" or a.motif_fin in {"false_alarm", "annule"}
    )
    active_alerts = sum(1 for a in alerts if a.fin is None)

    # Response time: from alert debut (or assignment) to firefighter arrival, plus resolution duration
    arrival_minutes = []
    resolution_minutes = []
    for a in alerts:
        iv = interventions_by_alert.get(a.id)
        if iv and iv.arrived_at and a.debut:
            arrival_minutes.append(max(0.0, (iv.arrived_at - a.debut).total_seconds() / 60.0))
        if a.fin and a.debut and a.status == "resolved":
            resolution_minutes.append(max(0.0, (a.fin - a.debut).total_seconds() / 60.0))

    avg_response_time = (
        round(sum(arrival_minutes) / len(arrival_minutes), 1) if arrival_minutes else None
    )
    avg_resolution_time = (
        round(sum(resolution_minutes) / len(resolution_minutes), 1) if resolution_minutes else None
    )

    # Coverage denominators per quartier (for fair comparison)
    household_counts = dict(
        db.session.query(Household.quartier_id, func.count(Household.id))
        .group_by(Household.quartier_id)
        .all()
    )
    sensor_counts = dict(
        db.session.query(Sensor.quartier_id, func.count(Sensor.id))
        .filter(Sensor.status == "active")
        .group_by(Sensor.quartier_id)
        .all()
    )

    quartiers = Quartier.query.join(Commune).order_by(Commune.nom, Quartier.nom).all()
    communes = Commune.query.order_by(Commune.nom).all()

    reported_by_q = defaultdict(int)
    confirmed_by_q = defaultdict(int)
    false_by_q = defaultdict(int)
    reported_by_c = defaultdict(int)
    confirmed_by_c = defaultdict(int)
    by_source = defaultdict(int)
    by_status = defaultdict(int)
    monthly_counts = defaultdict(lambda: {"reported": 0, "confirmed": 0, "false_alarm": 0})
    yearly_counts = defaultdict(lambda: {"reported": 0, "confirmed": 0, "false_alarm": 0})
    cause_counts = defaultdict(int)

    for a in alerts:
        q = a.quartier
        cid = q.commune_id if q else None
        is_conf = a.id in incidents_by_alert or a.status in confirmed_statuses
        is_false = a.status == "false_alarm" or a.motif_fin in {"false_alarm", "annule"}

        reported_by_q[a.quartier_id] += 1
        if cid:
            reported_by_c[cid] += 1
        if is_conf:
            confirmed_by_q[a.quartier_id] += 1
            if cid:
                confirmed_by_c[cid] += 1
        if is_false:
            false_by_q[a.quartier_id] += 1

        by_source[a.source] += 1
        by_status[a.status] += 1

        month_key = a.debut.strftime("%Y-%m")
        year_key = a.debut.strftime("%Y")
        monthly_counts[month_key]["reported"] += 1
        yearly_counts[year_key]["reported"] += 1
        if is_conf:
            monthly_counts[month_key]["confirmed"] += 1
            yearly_counts[year_key]["confirmed"] += 1
        if is_false:
            monthly_counts[month_key]["false_alarm"] += 1
            yearly_counts[year_key]["false_alarm"] += 1

        inc = incidents_by_alert.get(a.id)
        if inc:
            cause_key = inc.cause_category or "non_investigue"
            cause_counts[cause_key] += 1

    by_commune = []
    for c in communes:
        c_quartier_ids = [q.id for q in quartiers if q.commune_id == c.id]
        hh_total = sum(household_counts.get(qid, 0) for qid in c_quartier_ids)
        sen_total = sum(sensor_counts.get(qid, 0) for qid in c_quartier_ids)
        by_commune.append({
            "commune_id": c.id,
            "commune": c.nom,
            "reported": reported_by_c[c.id],
            "confirmed": confirmed_by_c[c.id],
            "registered_households": hh_total,
            "active_sensors": sen_total,
        })

    by_neighborhood = []
    for q in quartiers:
        if commune_id and q.commune_id != commune_id:
            continue
        if quartier_id and q.id != quartier_id:
            continue
        hh = household_counts.get(q.id, 0)
        sen = sensor_counts.get(q.id, 0)
        conf = confirmed_by_q[q.id]
        by_neighborhood.append({
            "quartier_id": q.id,
            "quartier": q.nom,
            "commune": q.commune,
            "reported": reported_by_q[q.id],
            "confirmed": conf,
            "false_alarms": false_by_q[q.id],
            "registered_households": hh,
            "active_sensors": sen,
            "confirmed_per_10_households": round((conf / hh) * 10, 2) if hh > 0 else None,
        })

    hotspots = []
    for a in alerts:
        q = a.quartier
        lat = a.latitude if a.latitude is not None else (q.latitude if q else None)
        lon = a.longitude if a.longitude is not None else (q.longitude if q else None)
        if lat is None or lon is None:
            continue
        weight = 3 if a.gravite == "grave" else (2 if a.gravite == "moyen" else 1)
        hotspots.append({
            "alert_id": a.id,
            "quartier": q.nom if q else None,
            "commune": q.commune if q else None,
            "latitude": lat,
            "longitude": lon,
            "status": a.status,
            "source": a.source,
            "gravite": a.gravite,
            "weight": weight,
            "debut": a.debut.isoformat(),
        })

    return {
        "summary": {
            "total_reported": total_reported,
            "confirmed_incidents": confirmed_incidents,
            "false_alarms": false_alarms,
            "active_alerts": active_alerts,
            "avg_response_time_minutes": avg_response_time,
            "avg_resolution_time_minutes": avg_resolution_time,
            "total_registered_households": sum(household_counts.values()),
            "total_active_sensors": sum(sensor_counts.values()),
            "methodology_note": (
                "Les alertes signalées reflètent l'activité de détection et de signalement; "
                "l'interprétation du risque par quartier tient compte du nombre de ménages et de capteurs déployés. "
                "Les causes proviennent uniquement des rapports d'enquête."
            ),
        },
        "by_commune": by_commune,
        "by_neighborhood": by_neighborhood,
        "trends": {
            "monthly": [
                {"period": k, **monthly_counts[k]} for k in sorted(monthly_counts.keys())
            ],
            "yearly": [
                {"period": k, **yearly_counts[k]} for k in sorted(yearly_counts.keys())
            ],
        },
        "by_cause": [
            {"cause": k, "total": v}
            for k, v in sorted(cause_counts.items(), key=lambda x: -x[1])
        ],
        "by_source": [{"source": k, "total": v} for k, v in by_source.items()],
        "by_status": [{"status": k, "total": v} for k, v in by_status.items()],
        "hotspots": hotspots,
    }
