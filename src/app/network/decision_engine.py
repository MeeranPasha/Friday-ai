from ..extensions import db
from ..models import DecisionRecord


def decide_connectivity_fault(component_type, component_id, incident_id=None, evidence=None):
    return DecisionRecord(
        event_id=f"{component_type.lower()}-{component_id}",
        incident_id=incident_id,
        prediction_id=None,
        classification="CONNECTIVITY_FAULT",
        severity="CRITICAL",
        evidence=evidence or {
            "component_type": component_type,
            "component_id": component_id,
            "source": "PERSISTED_NETWORK_STATE",
        },
        likely_cause=(
            "The affected link is operationally or administratively unavailable"
            if component_type == "LINK"
            else "The affected device is not in an operational state"
        ),
        confirmed_cause=None,
        action_permissions="SIMULATION_APPROVED",
        recommended_action=(
            "Verify the alternate route and component state; do not modify physical network configuration."
        ),
        decision_outcome="RECOVERY_PENDING",
    )


def decide_traffic_anomaly(prediction, observation, evidence=None):
    return DecisionRecord(
        event_id=f"observation-{observation.id}",
        incident_id=None,
        prediction_id=prediction.id,
        classification="TRAFFIC_ANOMALY",
        severity="HIGH",
        evidence=evidence or {
            "observation_id": observation.id,
            "anomaly_score": prediction.anomaly_score,
            "source_type": observation.source_type,
            "protocol": observation.protocol,
        },
        likely_cause="Unusual network-flow feature pattern",
        confirmed_cause=None,
        action_permissions="HUMAN_APPROVAL_REQUIRED",
        recommended_action=(
            "Investigate the observation and source/destination metadata. "
            "Physical network actions require separate authorization."
        ),
        decision_outcome="PENDING_INVESTIGATION",
    )
