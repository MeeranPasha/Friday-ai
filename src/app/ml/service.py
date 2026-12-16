import json
import uuid
import warnings
from datetime import timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import select
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import IsolationForest

from ..extensions import db, socketio
from ..models import (
    Alert,
    AnomalyPrediction,
    AuditLog,
    DecisionRecord,
    MLEvaluation,
    TrafficObservation,
    utcnow,
)
from .preprocessing import FEATURE_NAMES, prepare_feature_frame, records_to_frame


MODEL_NAME = "IsolationForest"
MODEL_DIRECTORY_NAME = "friday_ml"


def _model_directory(app):
    directory = Path(app.instance_path) / MODEL_DIRECTORY_NAME
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def status(app):
    from ..models import MLEvaluation

    directory = _model_directory(app)
    metadata_path = directory / "metadata.json"
    if not metadata_path.exists():
        return {
            "trained": False,
            "model_name": MODEL_NAME,
            "model_version": None,
            "feature_names": FEATURE_NAMES,
            "last_evaluation": None,
            "status": "MODEL NOT TRAINED",
        }
    with app.app_context():
        latest = db.session.query(MLEvaluation).order_by(MLEvaluation.evaluated_at.desc()).first()
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        metadata = {}
    return {
        "trained": bool(metadata.get("artifact")),
        "model_name": MODEL_NAME,
        "model_version": metadata.get("model_version"),
        "feature_names": FEATURE_NAMES,
        "last_evaluation": latest.to_dict() if latest else None,
        "trained_at": metadata.get("trained_at"),
        "dataset_name": metadata.get("dataset_name"),
        "dataset_metadata": metadata.get("dataset_metadata") or {},
        "rows_processed": (metadata.get("dataset_metadata") or {}).get("rows_processed"),
        "rows_loaded": (metadata.get("dataset_metadata") or {}).get("rows_loaded"),
        "rows_rejected": (metadata.get("dataset_metadata") or {}).get("rows_rejected"),
        "normal_records": (metadata.get("dataset_metadata") or {}).get("normal_records"),
        "attack_records": (metadata.get("dataset_metadata") or {}).get("attack_records"),
        "dataset_sha256": (metadata.get("dataset_metadata") or {}).get("sha256"),
        "csv_files": (metadata.get("dataset_metadata") or {}).get("csv_files") or [],
        "status": "TRAINED" if metadata.get("artifact") else "MODEL NOT TRAINED",
    }


def train(app, contamination=0.05, random_seed=42, observations=None, dataset=None):
    contamination = min(0.5, max(0.001, float(contamination)))
    random_seed = int(random_seed)

    if dataset is not None:
        features, labels, dataset_metadata = dataset
        dataset_name = dataset_metadata["dataset_name"]
    else:
        with app.app_context():
            rows = observations or db.session.query(TrafficObservation).order_by(TrafficObservation.observed_at.desc()).limit(10000).all()
        if len(rows) < 20:
            raise ValueError("At least 20 valid traffic observations are required for training.")
        frame = records_to_frame(rows)
        features, labels, rejected = prepare_feature_frame(frame)
        labels = None
        if len(features) < 20:
            raise ValueError("At least 20 valid traffic observations are required for training.")
        dataset_name = "Persisted traffic observations"
        dataset_metadata = {
            "dataset_name": dataset_name,
            "rows_loaded": len(rows),
            "rows_rejected": rejected,
            "sha256": None,
        }

    evaluation_features = None
    evaluation_labels = None
    if labels is not None:
        binary_labels, unknown = map_binary_labels(labels)
        if unknown or -1 in binary_labels:
            raise ValueError("Labelled training contains missing or unknown labels.")
        if len(set(binary_labels)) < 2:
            raise ValueError("Labelled training requires both normal and attack samples.")
        train_features, evaluation_features, train_labels, evaluation_labels = train_test_split(
            features,
            binary_labels,
            test_size=0.25,
            random_state=random_seed,
            stratify=binary_labels,
        )
        # Isolation Forest training is fitted only on normal rows from the training split.
        normal_mask = np.asarray(train_labels) == 1
        training_features = train_features.loc[normal_mask]
        if len(training_features) < 20:
            raise ValueError("At least 20 normal training records are required.")
    else:
        training_features = features

    pipeline = Pipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scaler", StandardScaler()),
        ("detector", IsolationForest(
            n_estimators=200,
            contamination=contamination,
            random_state=random_seed,
            n_jobs=-1,
        )),
    ])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=UserWarning)
        pipeline.fit(training_features)

    model_version = uuid.uuid4().hex[:12]
    directory = _model_directory(app)
    artifact = directory / f"isolation_forest_{model_version}.joblib"
    joblib.dump(pipeline, artifact)

    metadata = {
        "artifact": artifact.name,
        "model_version": model_version,
        "model_name": MODEL_NAME,
        "trained_at": utcnow().isoformat(),
        "dataset_name": dataset_name,
        "dataset_metadata": dataset_metadata,
        "features": FEATURE_NAMES,
        "contamination": contamination,
        "random_seed": random_seed,
    }
    (directory / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    evaluation = None
    if labels is not None:
        evaluation = evaluate(app, pipeline, evaluation_features, evaluation_labels, metadata)
    return metadata, evaluation


def load_model(app):
    directory = _model_directory(app)
    metadata_path = directory / "metadata.json"
    if not metadata_path.exists():
        return None, None
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    artifact_name = metadata.get("artifact")
    if not isinstance(artifact_name, str) or "/" in artifact_name or "\\" in artifact_name:
        return None, None
    artifact = (directory / artifact_name).resolve()
    if not str(artifact).startswith(str(directory.resolve())) or not artifact.exists():
        return None, None
    return joblib.load(artifact), metadata


def map_binary_labels(labels):
    known_attack_terms = (
        "attack", "anomaly", "malicious", "backdoor", "bot", "ddos", "dos",
        "exploit", "fuzzers", "generic", "infiltration", "portscan",
        "patator", "heartbleed", "reconnaissance", "shellcode", "worms",
    )
    mapped = []
    unknown = False
    for label in labels:
        text = str(label).strip().lower()
        if text in ("normal", "benign", "0"):
            mapped.append(1)
        elif text in ("attack", "anomaly", "malicious", "1") or any(
            term in text for term in known_attack_terms
        ):
            mapped.append(0)
        else:
            unknown = True
            mapped.append(-1)
    return mapped, unknown


def evaluate(app, pipeline, test_features, test_labels, metadata):
    if len(set(test_labels)) < 2:
        raise ValueError("Held-out evaluation requires both normal and attack samples.")
    predicted = pipeline.predict(test_features)
    predicted_labels = [1 if value == 1 else 0 for value in predicted]

    precision, recall, f1, _ = precision_recall_fscore_support(
        test_labels,
        predicted_labels,
        average="binary",
        pos_label=0,
        zero_division=0,
    )
    matrix = confusion_matrix(test_labels, predicted_labels, labels=[0, 1]).tolist()
    tp = matrix[0][0]
    fn = matrix[0][1]
    fp = matrix[1][0]
    tn = matrix[1][1]
    false_positive_rate = fp / (fp + tn) if fp + tn else None
    detection_rate = tp / (tp + fn) if tp + fn else None

    with app.app_context():
        evaluation = MLEvaluation(
            dataset_name=metadata["dataset_name"],
            dataset_version=metadata["dataset_metadata"].get("sha256") or "PERSISTED-OBSERVATIONS",
            model_name=MODEL_NAME,
            model_version=metadata["model_version"],
            feature_config={"feature_names": FEATURE_NAMES, "feature_count": len(FEATURE_NAMES)},
            training_parameters={"contamination": metadata["contamination"], "random_seed": metadata["random_seed"], "n_estimators": 200},
            evaluation_parameters={
                "mapping": "normal=1, attack=0; attack-oriented metrics use predicted attack=0",
                "test_fraction": 0.25,
                "stratified": True,
                "training_data": "normal rows only",
            },
            confusion_matrix=matrix,
            accuracy=round(float(accuracy_score(test_labels, predicted_labels)), 6),
            precision=round(float(precision), 6),
            recall=round(float(recall), 6),
            f1_score=round(float(f1), 6),
            false_positive_rate=round(float(false_positive_rate), 6) if false_positive_rate is not None else None,
            detection_rate=round(float(detection_rate), 6) if detection_rate is not None else None,
        )
        db.session.add(evaluation)
        db.session.commit()
        result = evaluation.to_dict()
    return result


def predict(app, observation, prediction_source="API"):
    pipeline, metadata = load_model(app)
    if pipeline is None:
        raise ValueError("MODEL NOT TRAINED")
    frame = records_to_frame([observation])
    features, _, rejected = prepare_feature_frame(frame)
    if len(features) != 1 or rejected:
        raise ValueError("Observation contains incompatible or invalid features.")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=UserWarning)
        prediction = int(pipeline.predict(features)[0])
        anomaly_score = float(pipeline.decision_function(features)[0])
    classification = "NORMAL" if prediction == 1 else "ANOMALOUS"
    with app.app_context():
        record = AnomalyPrediction(
            model_name=MODEL_NAME,
            model_version=metadata["model_version"],
            observation_id=observation.id,
            prediction_source=prediction_source,
            classification=classification,
            anomaly_score=round(anomaly_score, 8),
            decision_value=round(anomaly_score, 8),
            processing_status="COMPLETED",
            evidence={
                "feature_names": FEATURE_NAMES,
                "score_direction": "higher is more normal; negative/predict=-1 is anomalous",
                "source_type": observation.source_type,
            },
        )
        db.session.add(record)
        db.session.flush()

        if classification == "ANOMALOUS":
            existing_alert = db.session.scalar(
                select(Alert.id).where(
                    Alert.category == "ML_ANOMALY",
                    Alert.affected_component == str(observation.id),
                    Alert.status != "RESOLVED",
                ).limit(1)
            )
            if existing_alert is None:
                alert = Alert(
                    incident_id=None,
                    category="ML_ANOMALY",
                    severity="HIGH",
                    title="ML anomaly detected",
                    description="Isolation Forest detected anomalous network-observation features.",
                    affected_component=str(observation.id),
                    recommended_action="Investigate the observation, model evidence, and affected source/destination metadata.",
                    status="OPEN",
                )
                db.session.add(alert)
                db.session.flush()
                alert_id = alert.id
            else:
                alert_id = existing_alert

            from ..network.decision_engine import decide_traffic_anomaly
            decision = decide_traffic_anomaly(record, observation)
            db.session.add(decision)
        db.session.commit()
        record_id = record.id
        socketio.emit("friday:event", {
            "event_id": uuid.uuid4().hex,
            "occurred_at": utcnow().isoformat(),
            "type": "ml.prediction.updated",
            "entity_type": "TRAFFIC_OBSERVATION",
            "entity_id": str(observation.id),
            "details": record.to_dict(),
            "network_health": None,
        })
        return record.to_dict()
