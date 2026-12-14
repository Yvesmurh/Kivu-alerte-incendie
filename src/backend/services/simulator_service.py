"""Software IoT sensor simulator generating NORMAL, WARNING, and DANGER scenarios."""
import random

from models import Sensor
from services.detection_service import ingest_sensor_reading

SCENARIOS = ("NORMAL", "WARNING", "DANGER")


def generate_scenario_values(sensor: Sensor, scenario: str) -> dict:
    """Produce realistic readings relative to the sensor's thresholds."""
    mode = scenario.upper()
    if mode not in SCENARIOS:
        raise ValueError(f"Scénario invalide: {scenario}. Attendu: {', '.join(SCENARIOS)}")

    if mode == "NORMAL":
        return {
            "temperature": round(random.uniform(22.0, 29.5), 1),
            "smoke_level": round(random.uniform(35.0, 120.0), 1),
            "gas_level": round(random.uniform(25.0, 95.0), 1),
        }
    if mode == "WARNING":
        return {
            "temperature": round(sensor.temp_threshold * random.uniform(0.80, 0.94), 1),
            "smoke_level": round(sensor.smoke_threshold * random.uniform(0.70, 0.90), 1),
            "gas_level": round(sensor.gas_threshold * random.uniform(0.70, 0.90), 1),
        }
    # DANGER
    return {
        "temperature": round(max(75.0, sensor.temp_threshold * random.uniform(1.25, 1.55)), 1),
        "smoke_level": round(max(850.0, sensor.smoke_threshold * random.uniform(1.30, 1.65)), 1),
        "gas_level": round(max(700.0, sensor.gas_threshold * random.uniform(1.30, 1.65)), 1),
    }


def run_simulation(device_id: str, scenario: str, steps: int = 1) -> dict:
    """Execute 1 or more simulated readings through the standard ingestion pipeline."""
    sensor = Sensor.query.filter_by(device_id=device_id).first()
    if sensor is None:
        raise LookupError("Capteur introuvable.")

    steps = max(1, min(int(steps), 5))
    results = []
    for _ in range(steps):
        values = generate_scenario_values(sensor, scenario)
        res = ingest_sensor_reading(
            device_id=device_id,
            temperature=values["temperature"],
            smoke_level=values["smoke_level"],
            gas_level=values["gas_level"],
            sensor_status="active",
        )
        results.append(res)

    return {
        "device_id": device_id,
        "scenario": scenario.upper(),
        "steps_executed": len(results),
        "latest": results[-1],
        "results": results,
    }
