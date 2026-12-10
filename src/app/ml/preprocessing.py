import math

import pandas as pd


FEATURE_NAMES = [
    "flow_duration_ms",
    "total_forward_packets",
    "total_backward_packets",
    "total_bytes",
    "packet_size_mean",
    "packet_size_std",
    "flow_packet_rate",
    "flow_byte_rate",
    "source_port",
    "destination_port",
    "protocol_code",
    "inter_arrival_mean_ms",
    "tcp_flag_count",
]


COLUMN_ALIASES = {
    "flow_duration_ms": ("flow_duration_ms", "flow duration", "flow_duration", "flowduration"),
    "total_forward_packets": ("total_forward_packets", "total fwd packets", "total fwd packets", "subflow fwd packets"),
    "total_backward_packets": ("total_backward_packets", "total bwd packets", "total bwd packets", "subflow bwd packets"),
    "total_bytes": ("total_bytes", "total length", "total length of fwd packets", "total length of bwd packets"),
    "packet_size_mean": ("packet_size_mean", "average packet size", "packet length mean", "avg packet size"),
    "packet_size_std": ("packet_size_std", "packet length std", "packet size std"),
    "flow_packet_rate": ("flow_packet_rate", "flow packets/s", "flow packets per second", "flow_packets_s"),
    "flow_byte_rate": ("flow_byte_rate", "flow bytes/s", "flow bytes per second", "flow_bytes_s"),
    "source_port": ("source_port", "src port", "source port"),
    "destination_port": ("destination_port", "dst port", "destination port"),
    "protocol_code": ("protocol_code", "protocol"),
    "inter_arrival_mean_ms": ("inter_arrival_mean_ms", "flow iat mean", "iat mean"),
    "tcp_flag_count": ("tcp_flag_count", "syn flag count", "ack flag count", "psh flag count"),
}


def normalize_column_name(name):
    return str(name).strip().lower().replace("-", "_").replace("/", "_").replace(" ", "_")


def resolve_columns(columns):
    normalized = {normalize_column_name(column): column for column in columns}
    resolved = {}
    for feature, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            normalized_alias = normalize_column_name(alias)
            if normalized_alias in normalized:
                resolved[feature] = normalized[normalized_alias]
                break
    return resolved


def protocol_code(value):
    if value is None:
        return 0.0
    text = str(value).strip().upper()
    if text.isdigit():
        return float(text)
    return {"TCP": 6.0, "UDP": 17.0, "ICMP": 1.0, "GRE": 47.0, "ESP": 50.0}.get(text, 0.0)


def prepare_feature_frame(records):
    if isinstance(records, pd.DataFrame):
        frame = records.copy()
        resolved = resolve_columns(frame.columns)
        label_column = next(
            (
                column
                for column in frame.columns
                if normalize_column_name(column) in {"label", "class", "attack", "attack_label"}
            ),
            None,
        )
    else:
        frame = pd.DataFrame(records)
        resolved = resolve_columns(frame.columns)
        label_column = next(
            (
                column
                for column in frame.columns
                if normalize_column_name(column) in {"label", "class", "attack", "attack_label"}
            ),
            None,
        )

    output = pd.DataFrame(index=frame.index)
    invalid_mask = pd.Series(False, index=frame.index)

    fwd_column = next(
        (column for column in frame.columns if normalize_column_name(column) in {"total_length_of_fwd_packets"}),
        None,
    )
    bwd_column = next(
        (column for column in frame.columns if normalize_column_name(column) in {"total_length_of_bwd_packets"}),
        None,
    )
    if fwd_column is not None and bwd_column is not None:
        output["total_bytes"] = (
            pd.to_numeric(frame[fwd_column], errors="coerce")
            .add(pd.to_numeric(frame[bwd_column], errors="coerce"))
        )

    for feature in FEATURE_NAMES:
        if feature == "total_bytes" and "total_bytes" in output:
            continue
        if feature == "protocol_code":
            source_column = resolved.get(feature)
            if source_column is None:
                output[feature] = 0.0
            else:
                codes = frame[source_column].map(protocol_code)
                output[feature] = pd.to_numeric(codes, errors="coerce").fillna(0.0)
            continue

        source_column = resolved.get(feature)
        if source_column is None:
            output[feature] = None
            continue
        series = pd.to_numeric(frame[source_column], errors="coerce")
        output[feature] = series
        invalid_mask |= series.isin([float("inf"), float("-inf")])
        invalid_mask |= series.lt(0)
        invalid_mask |= series.map(lambda value: isinstance(value, str))

    output = output.replace([float("inf"), float("-inf")], float("nan"))
    output = output.mask(output.lt(0))
    output = output.loc[~invalid_mask]

    labels = []
    if label_column is not None:
        labels = frame.loc[~invalid_mask, label_column].fillna("").astype(str).str.strip().tolist()

    output = output.reindex(columns=FEATURE_NAMES)
    rejected = int(invalid_mask.sum())
    return output.reset_index(drop=True), labels, rejected


def records_to_frame(observations):
    records = []
    for observation in observations:
        records.append({
            "flow_duration_ms": observation.flow_duration_ms,
            "total_forward_packets": observation.total_forward_packets,
            "total_backward_packets": observation.total_backward_packets,
            "total_bytes": observation.total_bytes,
            "packet_size_mean": observation.packet_size_mean,
            "packet_size_std": observation.packet_size_std,
            "flow_packet_rate": observation.flow_packet_rate,
            "flow_byte_rate": observation.flow_byte_rate,
            "source_port": observation.source_port,
            "destination_port": observation.destination_port,
            "protocol": observation.protocol,
            "inter_arrival_mean_ms": observation.inter_arrival_mean_ms,
            "tcp_flag_count": observation.tcp_flag_count,
        })
    return pd.DataFrame(records)
