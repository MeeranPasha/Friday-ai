import io

from sqlalchemy import select

from src.app.extensions import db
from src.app.ml.preprocessing import prepare_feature_frame
from src.app.ml.dataset import validate_and_load_csv
from src.app.models import TrafficObservation


def login_admin(client):
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "AdminPassword123!"},
    )
    assert response.status_code == 200
    return response.json["csrf_token"]


def test_preprocessing_handles_missing_values_and_rejects_invalid_numbers():
    frame, labels, rejected = prepare_feature_frame([
        {
            "flow_duration_ms": 100,
            "total_forward_packets": 10,
            "total_backward_packets": 5,
            "total_bytes": 1500,
            "packet_size_mean": 100,
            "packet_size_std": 20,
            "flow_packet_rate": 100,
            "flow_byte_rate": 15000,
            "protocol": "TCP",
        },
        {
            "flow_duration_ms": -1,
            "total_forward_packets": "not-a-number",
            "protocol": "UDP",
        },
    ])
    assert len(frame) == 1
    assert rejected == 1
    assert labels == []


def test_valid_dataset_loader_supports_cic_aliases_and_labels(tmp_path):
    dataset = tmp_path / "cic_test.csv"
    dataset.write_text(
        "Flow Duration,Total Fwd Packets,Total Backward Packets,"
        "Total Length of Fwd Packets,Protocol,Label\n"
        "100,10,5,1000,TCP,BENIGN\n"
        "200,20,10,2000,UDP,DoS\n",
        encoding="utf-8",
    )
    features, labels, metadata = validate_and_load_csv(dataset)
    assert len(features) == 2
    assert labels == ["BENIGN", "DoS"]
    assert metadata["rows_loaded"] == 2
    assert metadata["sha256"]


def test_traffic_observation_validation_and_persistence(client):
    token = login_admin(client)
    invalid = client.post(
        "/api/traffic/observations",
        headers={"X-CSRF-Token": token},
        json={"source_type": "APPLICATION_LOG", "total_forward_packets": -1},
    )
    assert invalid.status_code == 400

    created = client.post(
        "/api/traffic/observations",
        headers={"X-CSRF-Token": token},
        json={
            "source_type": "APPLICATION_LOG",
            "source_address": "h1",
            "destination_address": "h2",
            "protocol": "TCP",
            "flow_duration_ms": 100,
            "total_forward_packets": 10,
            "total_backward_packets": 5,
            "packets_sent": 100,
            "packets_received": 80,
            "total_bytes": 1500,
        },
    )
    assert created.status_code == 201
    observation_id = created.json["observation"]["id"]

    listed = client.get("/api/traffic/observations")
    assert listed.status_code == 200
    assert any(item["id"] == observation_id for item in listed.json["observations"])


def test_unsupported_simulated_and_live_capture_sources_are_rejected(client):
    token = login_admin(client)
    for source_type in ("SIMULATED", "LIVE_CAPTURE"):
        response = client.post(
            "/api/traffic/observations",
            headers={"X-CSRF-Token": token},
            json={"source_type": source_type},
        )
        assert response.status_code == 400


def test_isolation_forest_can_train_persist_and_predict(client):
    token = login_admin(client)
    for index in range(20):
        created = client.post(
            "/api/traffic/observations",
            headers={"X-CSRF-Token": token},
            json={
                "source_type": "APPLICATION_LOG",
                "source_address": f"h{index % 2}",
                "destination_address": "h2",
                "protocol": "TCP",
                "flow_duration_ms": 100 + index,
                "total_forward_packets": 10 + index,
                "total_backward_packets": 5,
                "packets_sent": 100,
                "packets_received": 95,
                "total_bytes": 1500 + index,
            },
        )
        assert created.status_code == 201

    trained = client.post(
        "/api/ml/train",
        headers={"X-CSRF-Token": token},
        json={"contamination": 0.1, "random_seed": 42},
    )
    assert trained.status_code == 201, trained.json
    assert trained.json["model"]["model_name"] == "IsolationForest"
    assert trained.json["model"]["features"]

    status = client.get("/api/ml/status")
    assert status.status_code == 200
    assert status.json["ml"]["trained"] is True

    observation_id = client.get("/api/traffic/observations").json["observations"][0]["id"]
    predicted = client.post(
        f"/api/traffic/observations/{observation_id}/predict",
        headers={"X-CSRF-Token": token},
    )
    assert predicted.status_code == 200
    assert predicted.json["prediction"]["classification"] in ("NORMAL", "ANOMALOUS")
    assert predicted.json["prediction"]["processing_status"] == "COMPLETED"


def test_network_metrics_use_persisted_packet_counts(client):
    token = login_admin(client)
    client.post(
        "/api/traffic/observations",
        headers={"X-CSRF-Token": token},
        json={
            "source_type": "APPLICATION_LOG",
            "packets_sent": 100,
            "packets_received": 80,
        },
    )
    metrics = client.get("/api/network/metrics")
    assert metrics.status_code == 200
    assert metrics.json["network"]["packet_loss_pct"] == 20.0


def test_ml_api_requires_admin_for_training(client):
    response = client.post(
        "/api/auth/login",
        json={"username": "analyst", "password": "AnalystPassword123!"},
    )
    denied = client.post(
        "/api/ml/train",
        headers={"X-CSRF-Token": response.json["csrf_token"]},
        json={},
    )
    assert denied.status_code == 403


def test_cic_dataset_inventory_lists_real_folder(client):
    token = login_admin(client)
    response = client.get("/api/ml/datasets/cic-ids2017")
    assert response.status_code == 200
    assert response.json["available"] is True
    assert len(response.json["csv_files"]) == 8
    names = {item["name"] for item in response.json["csv_files"]}
    assert "Friday-WorkingHours-Afternoon-DDos.pcap_ISCX.csv" in names
    assert "Wednesday-workingHours.pcap_ISCX.csv" in names


def test_cic_ids2017_loader_uses_real_schema_and_labels():
    from src.app.ml.dataset import load_cic_folder

    features, labels, metadata = load_cic_folder(
        "MachineLearningCSV",
        chunk_size=5000,
        max_training_rows=10000,
        random_seed=42,
    )
    assert len(features) == len(labels) == 10000
    assert metadata["rows_loaded"] > len(labels)
    assert metadata["rows_processed"] == 10000
    assert metadata["normal_records"] > 0
    assert metadata["attack_records"] > 0
    assert "Destination Port" not in features.columns
    assert "flow_duration_ms" in features.columns


def test_cic_ids2017_training_persists_real_evaluation(client):
    token = login_admin(client)
    trained = client.post(
        "/api/ml/train/cic-ids2017",
        headers={"X-CSRF-Token": token},
        json={"contamination": 0.05, "random_seed": 42, "max_training_rows": 10000},
    )
    assert trained.status_code == 201, trained.json
    assert trained.json["dataset"]["rows_processed"] == 10000
    assert trained.json["evaluation"]["accuracy"] is not None
    assert trained.json["evaluation"]["precision"] is not None
    assert trained.json["evaluation"]["recall"] is not None
    assert trained.json["evaluation"]["f1_score"] is not None
    assert trained.json["evaluation"]["false_positive_rate"] is not None
    assert trained.json["evaluation"]["detection_rate"] is not None

    status = client.get("/api/ml/status")
    assert status.status_code == 200
    assert status.json["ml"]["trained"] is True
    assert status.json["ml"]["dataset_name"] == "CIC-IDS2017 MachineLearningCSV"


def test_health_endpoint_performs_database_readiness_check(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json["status"] == "ok"
    assert response.json["database"] == "connected"


def test_packet_observation_rejects_received_over_sent(client):
    token = login_admin(client)
    response = client.post(
        "/api/traffic/observations",
        headers={"X-CSRF-Token": token},
        json={
            "source_type": "APPLICATION_LOG",
            "packets_sent": 50,
            "packets_received": 80,
        },
    )
    assert response.status_code == 400
    assert "packets_received" in response.json["error"]


def test_unknown_training_labels_are_rejected():
    from src.app.ml.service import map_binary_labels

    mapped, unknown = map_binary_labels(["BENIGN", "UnknownLabel"])
    assert mapped == [1, -1]
    assert unknown is True


def test_training_preserves_all_missing_feature_in_model_schema(app):
    import pandas as pd

    from src.app.ml.preprocessing import FEATURE_NAMES
    from src.app.ml.service import load_model, train

    row_count = 120
    features = pd.DataFrame({
        name: [float(index + feature_index) for index in range(row_count)]
        for feature_index, name in enumerate(FEATURE_NAMES)
    })
    features["source_port"] = [None] * row_count
    labels = ["BENIGN"] * 60 + ["DoS"] * 60

    train(
        app,
        random_seed=42,
        dataset=(features, labels, {"dataset_name": "all-empty-feature regression"}),
    )
    pipeline, _ = load_model(app)

    transformed = pipeline.named_steps["imputer"].transform(features)
    assert transformed.shape[1] == len(FEATURE_NAMES)
    assert pipeline.predict(features).shape == (row_count,)
