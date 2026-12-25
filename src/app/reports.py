"""Real database-backed report generation (JSON preview, CSV, and PDF) for FRIDAY AI."""

import csv
from datetime import datetime, timedelta, timezone
from io import StringIO
import json

from sqlalchemy import select

from .extensions import db
from .models import (
    Incident,
    NetworkDevice,
    NetworkLink,
    PacketSimulation,
    PacketSimulationEvent,
    PacketSimulationRun,
    RecoveryVerification,
    SystemSetting,
)

REPORT_TYPES = {
    "topology": "Network Topology Report",
    "device_health": "Device Health Report",
    "connection_health": "Connection Health Report",
    "packet_simulation": "Packet Simulation Report",
    "packet_delivery": "Packet Delivery and Drop Report",
    "network_failure": "Network Failure Report",
    "recovery_operations": "Recovery Operations Report",
    "incident_history": "Incident History Report",
    "simulation_run": "Simulation Run Report",
}


def _escape_pdf_text(text):
    safe = str(text or "").encode("latin-1", "replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf_bytes(title, metadata_lines, headers, rows):
    """Build a clean, valid multi-page PDF document from tabular report data."""
    page_width, page_height = 612, 792
    margin_x = 36
    y_start = 748
    line_height = 13

    lines = [
        ("HEAD", f"FRIDAY AI — {title}"),
        *[("META", line) for line in metadata_lines],
        ("RULE", ""),
    ]

    col_widths = []
    if headers:
        max_cols = len(headers)
        usable_chars = 96
        base_w = max(8, usable_chars // max_cols)
        col_widths = [base_w] * max_cols
        header_line = " | ".join(str(h)[:w].ljust(w) for h, w in zip(headers, col_widths))
        lines.append(("COL", header_line))
        lines.append(("RULE", ""))
        for row in rows:
            row_line = " | ".join(
                str(val if val is not None else "—")[:w].ljust(w)
                for val, w in zip(row, col_widths)
            )
            lines.append(("ROW", row_line))
    if not rows:
        lines.append(("ROW", "No persisted records matched the selected report filters."))

    pages_lines = []
    current_page = []
    y = y_start
    for kind, text in lines:
        if y < 48:
            pages_lines.append(current_page)
            current_page = []
            y = y_start
        current_page.append((kind, text, y))
        y -= line_height + (4 if kind == "HEAD" else 0)
    if current_page or not pages_lines:
        pages_lines.append(current_page)

    objects = []

    def add_obj(body):
        objects.append(body)
        return len(objects)

    font_reg_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>")
    font_bold_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold >>")
    pages_id = add_obj("")  # placeholder
    page_ids = []

    for page_idx, page_items in enumerate(pages_lines, start=1):
        stream_cmds = ["BT"]
        for kind, text, y_pos in page_items:
            if kind == "HEAD":
                stream_cmds.append(f"/F2 12 Tf 1 0 0 1 {margin_x} {y_pos} Tm ({_escape_pdf_text(text)}) Tj")
            elif kind == "META":
                stream_cmds.append(f"/F1 8.5 Tf 1 0 0 1 {margin_x} {y_pos} Tm ({_escape_pdf_text(text)}) Tj")
            elif kind == "COL":
                stream_cmds.append(f"/F2 8 Tf 1 0 0 1 {margin_x} {y_pos} Tm ({_escape_pdf_text(text)}) Tj")
            elif kind == "RULE":
                stream_cmds.append(f"/F1 8 Tf 1 0 0 1 {margin_x} {y_pos} Tm ({'-' * 96}) Tj")
            else:
                stream_cmds.append(f"/F1 8 Tf 1 0 0 1 {margin_x} {y_pos} Tm ({_escape_pdf_text(text)}) Tj")
        footer = f"Page {page_idx} of {len(pages_lines)} | FRIDAY AI Network Operations Platform"
        stream_cmds.append(f"/F1 8 Tf 1 0 0 1 {margin_x} 24 Tm ({_escape_pdf_text(footer)}) Tj")
        stream_cmds.append("ET")
        stream_data = "\n".join(stream_cmds)
        content_id = add_obj(f"<< /Length {len(stream_data.encode('latin-1'))} >>\nstream\n{stream_data}\nendstream")
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {page_width} {page_height}] "
            f"/Resources << /Font << /F1 {font_reg_id} 0 R /F2 {font_bold_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        )
        page_ids.append(page_id)

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>"
    catalog_id = add_obj(f"<< /Type /Catalog /Pages {pages_id} 0 R >>")

    chunks = ["%PDF-1.4\n"]
    offsets = []
    for idx, obj_body in enumerate(objects, start=1):
        offsets.append(sum(len(c.encode("latin-1")) for c in chunks))
        chunks.append(f"{idx} 0 obj\n{obj_body}\nendobj\n")

    xref_offset = sum(len(c.encode("latin-1")) for c in chunks)
    chunks.append(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n")
    for offset in offsets:
        chunks.append(f"{offset:010d} 00000 n \n")
    chunks.append(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n"
    )
    return "".join(chunks).encode("latin-1")


def _active_network_summary():
    setting = db.session.get(SystemSetting, "active_network_metadata")
    if setting and setting.value:
        try:
            data = json.loads(setting.value)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {"name": "Active Topology", "network_id": "persisted"}


def generate_report_data(
    report_type,
    days=30,
    simulation_id=None,
    network_id=None,
    status_filter=None,
):
    if report_type not in REPORT_TYPES:
        raise ValueError(f"Unsupported report type: {report_type}")

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    active_net = _active_network_summary()
    network_label = network_id or active_net.get("network_id") or "all"
    network_name = active_net.get("name") or "Persisted Network"

    headers = []
    rows = []

    if report_type == "topology":
        devices = db.session.scalars(select(NetworkDevice).order_by(NetworkDevice.device_id)).all()
        links = db.session.scalars(select(NetworkLink).order_by(NetworkLink.id)).all()
        headers = ["Category", "Identifier", "Name / Endpoints", "Type", "IP / Bandwidth", "Status"]
        for d in devices:
            rows.append(["DEVICE", d.device_id, d.name, d.device_type, d.ip_address or "Unconfigured", d.status])
        for l in links:
            rows.append(["LINK", f"#{l.id}", f"{l.source_id} <-> {l.target_id}", l.connection_type, l.bandwidth or "Default", l.status])

    elif report_type == "device_health":
        devices = db.session.scalars(select(NetworkDevice).order_by(NetworkDevice.device_id)).all()
        if status_filter:
            devices = [d for d in devices if d.status.upper() == status_filter.upper()]
        headers = ["Device ID", "Name", "Type", "IP Address", "Location", "Status"]
        for d in devices:
            rows.append([d.device_id, d.name, d.device_type, d.ip_address or "—", d.location or "—", d.status])

    elif report_type == "connection_health":
        links = db.session.scalars(select(NetworkLink).order_by(NetworkLink.id)).all()
        if status_filter:
            links = [l for l in links if l.status.upper() == status_filter.upper()]
        headers = ["Link ID", "Source", "Target", "Type", "Bandwidth", "Latency ms", "Admin", "Status"]
        for l in links:
            rows.append([l.id, l.source_id, l.target_id, l.connection_type, l.bandwidth or "—", l.latency_ms, l.administrative_state, l.status])

    elif report_type in ("packet_simulation", "packet_delivery"):
        stmt = select(PacketSimulation).where(PacketSimulation.started_at >= cutoff).order_by(PacketSimulation.started_at.desc())
        if simulation_id:
            stmt = stmt.where(PacketSimulation.simulation_id == simulation_id)
        packets = db.session.scalars(stmt).all()
        if network_id:
            run_ids = {
                r.simulation_id
                for r in db.session.scalars(select(PacketSimulationRun)).all()
                if (r.request_data or {}).get("network_id") == network_id
            }
            packets = [p for p in packets if p.simulation_id in run_ids]
        if status_filter:
            packets = [p for p in packets if p.status.upper() == status_filter.upper()]
        if report_type == "packet_simulation":
            headers = ["Packet ID", "Run ID", "Source", "Destination", "Protocol", "Status", "Latency ms", "Path"]
            for p in packets[:500]:
                rows.append([p.packet_id[:12], p.simulation_id[:10], p.source_device_id, p.destination_device_id, p.protocol, p.status, p.latency_ms, " -> ".join(p.forwarding_path or [])])
        else:
            headers = ["Packet ID", "Protocol", "Source IP", "Dest IP", "Status", "Drop Reason", "TTL Rem", "Started At"]
            for p in packets[:500]:
                rows.append([p.packet_id[:12], p.protocol, p.source_ip, p.destination_ip, p.status, p.drop_reason or "None", p.remaining_ttl, p.started_at.isoformat()])

    elif report_type in ("network_failure", "incident_history"):
        stmt = select(Incident).where(Incident.created_at >= cutoff).order_by(Incident.created_at.desc())
        incidents = db.session.scalars(stmt).all()
        if status_filter:
            incidents = [i for i in incidents if i.status.upper() == status_filter.upper()]
        headers = ["Incident ID", "Type", "Component", "Category", "Severity", "Status", "Detection ms", "MTTR ms", "Created At"]
        for i in incidents:
            rows.append([i.id, i.affected_component_type, i.affected_component_id, i.category, i.severity, i.status, i.detection_ms, i.total_recovery_ms, i.created_at.isoformat()])

    elif report_type == "recovery_operations":
        incidents = db.session.scalars(select(Incident).where(Incident.created_at >= cutoff).order_by(Incident.created_at.desc())).all()
        verifications = {
            v.incident_id: v
            for v in db.session.scalars(select(RecoveryVerification)).all()
        }
        headers = ["Incident ID", "Component", "Status", "Backup Route", "Verified", "Method", "Total Recovery ms"]
        for i in incidents:
            ver = verifications.get(i.id)
            rows.append([
                i.id,
                i.affected_component_id,
                i.status,
                " -> ".join(i.backup_route) if i.backup_route else "None",
                "YES" if ver and ver.successful else "NO" if ver else "PENDING",
                i.resolution.method if i.resolution else "AUTO/PENDING",
                i.total_recovery_ms,
            ])

    elif report_type == "simulation_run":
        runs = db.session.scalars(select(PacketSimulationRun).where(PacketSimulationRun.created_at >= cutoff).order_by(PacketSimulationRun.created_at.desc())).all()
        if network_id:
            runs = [r for r in runs if (r.request_data or {}).get("network_id") == network_id]
        if simulation_id:
            runs = [r for r in runs if r.simulation_id == simulation_id]
        if status_filter:
            runs = [r for r in runs if r.status.upper() == status_filter.upper()]
        headers = ["Simulation ID", "Network ID", "Protocol", "Status", "Events", "Speed", "Created At"]
        for r in runs:
            req = r.request_data or {}
            rows.append([r.simulation_id[:12], req.get("network_id") or "persisted", req.get("protocol") or "ICMP", r.status, r.event_sequence, f"{req.get('speed', 1)}x", r.created_at.isoformat()])

    metadata = {
        "report_type": report_type,
        "title": REPORT_TYPES[report_type],
        "generated_at": now.isoformat(),
        "reporting_period_days": days,
        "source_network": network_name,
        "network_id": network_label,
        "simulation_id": simulation_id or "All runs",
        "record_count": len(rows),
    }
    return {
        "metadata": metadata,
        "headers": headers,
        "rows": rows,
    }


def render_report_csv(report):
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(report["headers"])
    for row in report["rows"]:
        writer.writerow(row)
    return output.getvalue()


def render_report_pdf(report):
    meta = report["metadata"]
    meta_lines = [
        f"Generated: {meta['generated_at']} | Period: Last {meta['reporting_period_days']} days",
        f"Network: {meta['source_network']} ({meta['network_id']}) | Run: {meta['simulation_id']} | Records: {meta['record_count']}",
    ]
    return build_pdf_bytes(meta["title"], meta_lines, report["headers"], report["rows"])
