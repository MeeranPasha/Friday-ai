import hashlib
from pathlib import Path

import pandas as pd

from .preprocessing import prepare_feature_frame


def validate_and_load_csv(path, chunk_size=50000, max_rows=None):
    dataset_path = Path(path)
    if not dataset_path.exists() or not dataset_path.is_file():
        raise ValueError("Dataset file does not exist.")
    if dataset_path.suffix.lower() != ".csv":
        raise ValueError("Only CSV dataset files are supported.")
    if max_rows is not None:
        max_rows = int(max_rows)

    frames = []
    labels = []
    rejected = 0
    row_count = 0
    digest = hashlib.sha256()
    with dataset_path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)

    for chunk in pd.read_csv(dataset_path, chunksize=chunk_size, low_memory=False):
        row_count += len(chunk)
        if max_rows is not None and row_count > max_rows:
            raise ValueError("Dataset exceeds the 500000-row training limit.")
        prepared, chunk_labels, chunk_rejected = prepare_feature_frame(chunk)
        if not prepared.empty:
            prepared = prepared.reset_index(drop=True)
            if chunk_labels:
                prepared["_label"] = chunk_labels[:len(prepared)]
            frames.append(prepared)
        if chunk_labels:
            labels.extend(chunk_labels)
        rejected += chunk_rejected

    if not frames:
        raise ValueError("No valid numeric network records were found.")
    combined = pd.concat(frames, ignore_index=True)
    duplicate_count = int(combined.duplicated().sum()) if "_label" not in combined else int(combined.duplicated(subset=[column for column in combined.columns if column != "_label"]).sum())
    if "_label" in combined:
        combined = combined.drop_duplicates(subset=[column for column in combined.columns if column != "_label"])
        labels = combined["_label"].astype(str).str.strip().tolist()
        features = combined.drop(columns=["_label"])
    else:
        features = combined.drop_duplicates()
        labels = None
    if labels is not None and len(labels) != len(features):
        raise ValueError("Label and feature rows are incompatible.")
    return features, labels, {
        "rows_loaded": row_count,
        "rows_rejected": rejected,
        "duplicates_removed": duplicate_count,
        "sha256": digest.hexdigest(),
    }


def load_cic_folder(folder, chunk_size=50000, max_training_rows=300000, random_seed=42):
    root = Path(folder)
    if not root.exists() or not root.is_dir():
        raise ValueError("CIC-IDS2017 MachineLearningCSV folder does not exist.")
    csv_files = sorted(path for path in root.rglob("*.csv") if path.is_file())
    if not csv_files:
        raise ValueError("No CIC-IDS2017 CSV files were found.")

    import pandas as pd

    frames = []
    row_count = 0
    rejected = 0
    digest = hashlib.sha256()
    total_valid = 0
    collection_limit = max(int(max_training_rows), 150000)

    for csv_path in csv_files:
        with csv_path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        for chunk in pd.read_csv(csv_path, chunksize=chunk_size, low_memory=False):
            row_count += len(chunk)
            prepared, chunk_labels, chunk_rejected = prepare_feature_frame(chunk)
            rejected += chunk_rejected
            if prepared.empty:
                continue
            prepared = prepared.reset_index(drop=True)
            prepared["_label"] = chunk_labels[:len(prepared)]

            remaining = collection_limit - total_valid
            if remaining <= 0:
                break
            selected_count = min(len(prepared), remaining)
            if selected_count < len(prepared):
                prepared = prepared.sample(
                    n=selected_count,
                    random_state=random_seed + len(frames),
                )
            prepared = prepared.reset_index(drop=True)
            frames.append(prepared)
            total_valid += len(prepared)
            if total_valid >= max_training_rows:
                collected_labels = [
                    str(label).strip().upper()
                    for frame in frames
                    for label in frame["_label"].tolist()
                ]
                has_normal = "BENIGN" in collected_labels
                has_attack = any(label != "BENIGN" for label in collected_labels)
                if has_normal and has_attack:
                    break
        if total_valid >= collection_limit:
            break

    if not frames:
        raise ValueError("No valid CIC-IDS2017 numeric records were found.")
    combined = pd.concat(frames, ignore_index=True)
    duplicate_count = int(combined.duplicated(subset=[column for column in combined.columns if column != "_label"]).sum())
    combined = combined.drop_duplicates(subset=[column for column in combined.columns if column != "_label"])
    if len(combined) > max_training_rows:
        is_normal = combined["_label"].astype(str).str.strip().str.upper().eq("BENIGN")
        normal = combined.loc[is_normal]
        attack = combined.loc[~is_normal]
        normal_count = int(round(max_training_rows * len(normal) / len(combined)))
        normal_count = min(normal_count, len(normal))
        attack_count = max_training_rows - normal_count
        attack_count = min(attack_count, len(attack))
        if attack_count < max_training_rows - normal_count:
            normal_count = max_training_rows - attack_count
        sampled = pd.concat([
            normal.sample(n=normal_count, random_state=random_seed),
            attack.sample(n=attack_count, random_state=random_seed + 1),
        ]).sample(frac=1, random_state=random_seed + 2)
        combined = sampled.reset_index(drop=True)
    labels = combined["_label"].astype(str).str.strip().tolist()
    features = combined.drop(columns=["_label"])

    normal_count = sum(str(label).strip().upper() == "BENIGN" for label in labels)
    attack_count = len(labels) - normal_count
    if not normal_count or not attack_count:
        raise ValueError("CIC-IDS2017 training requires both BENIGN and attack records.")

    return features, labels, {
        "dataset_name": "CIC-IDS2017 MachineLearningCSV",
        "rows_loaded": row_count,
        "rows_processed": len(labels),
        "rows_rejected": rejected,
        "duplicates_removed": duplicate_count,
        "sha256": digest.hexdigest(),
        "csv_files": [path.name for path in csv_files],
        "normal_records": normal_count,
        "attack_records": attack_count,
    }
