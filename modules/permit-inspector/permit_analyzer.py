"""
Permit & Inspection Analyzer -- Building permit anomaly detection.

Analyzes building permit and inspection data for anomalies: unusual approval
rates, fast-tracked permits, repeat applicant patterns, geographic clustering.

Part of the Agent Watchdog project:
https://github.com/rayhe/agent-watchdog
"""

import argparse
import csv
import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import yaml


DB_NAME = "permits.db"


def load_config(config_path: str) -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def init_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS permits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            permit_id TEXT UNIQUE,
            address TEXT,
            applicant TEXT,
            permit_type TEXT,
            date_submitted TEXT,
            date_approved TEXT,
            inspector TEXT,
            inspections_count INTEGER,
            pass_fail TEXT,
            latitude REAL,
            longitude REAL,
            days_to_approval INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS anomalies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            anomaly_type TEXT NOT NULL,
            severity TEXT DEFAULT 'medium',
            description TEXT NOT NULL,
            entity TEXT,
            metric_value REAL,
            population_mean REAL,
            population_std REAL,
            zscore REAL,
            evidence TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    return conn


def ingest_csv(conn: sqlite3.Connection, csv_path: str) -> int:
    """Ingest permit data from a CSV file."""
    count = 0
    with open(csv_path) as f:
        reader = csv.DictReader(f)
        for row in reader:
            # Calculate days to approval
            days = None
            if row.get("date_submitted") and row.get("date_approved"):
                try:
                    submitted = datetime.strptime(row["date_submitted"], "%Y-%m-%d")
                    approved = datetime.strptime(row["date_approved"], "%Y-%m-%d")
                    days = (approved - submitted).days
                except ValueError:
                    pass

            try:
                conn.execute(
                    """INSERT OR IGNORE INTO permits
                       (permit_id, address, applicant, permit_type, date_submitted,
                        date_approved, inspector, inspections_count, pass_fail,
                        latitude, longitude, days_to_approval)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        row.get("permit_id", ""),
                        row.get("address", ""),
                        row.get("applicant", ""),
                        row.get("permit_type", ""),
                        row.get("date_submitted", ""),
                        row.get("date_approved", ""),
                        row.get("inspector", ""),
                        int(row.get("inspections_count", 0) or 0),
                        row.get("pass_fail", ""),
                        float(row["latitude"]) if row.get("latitude") else None,
                        float(row["longitude"]) if row.get("longitude") else None,
                        days,
                    ),
                )
                count += 1
            except (sqlite3.IntegrityError, ValueError) as e:
                print(f"  Skipped row: {e}")

    conn.commit()
    print(f"Ingested {count} permits from {csv_path}")
    return count


# ---------- Statistical Helpers ----------


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0


def std_dev(values: list[float]) -> float:
    if len(values) < 2:
        return 0
    m = mean(values)
    variance = sum((x - m) ** 2 for x in values) / (len(values) - 1)
    return math.sqrt(variance)


def zscore(value: float, m: float, sd: float) -> float:
    return (value - m) / sd if sd > 0 else 0


# ---------- Anomaly Detection ----------


def analyze_inspector_approval_rates(
    conn: sqlite3.Connection, threshold_z: float = 2.0
) -> list[dict]:
    """Flag inspectors with unusually high or low approval rates."""
    rows = conn.execute("""
        SELECT inspector,
               COUNT(*) as total,
               SUM(CASE WHEN pass_fail = 'pass' THEN 1 ELSE 0 END) as passes
        FROM permits
        WHERE inspector != '' AND pass_fail != ''
        GROUP BY inspector
        HAVING total >= 10
    """).fetchall()

    if not rows:
        return []

    rates = {r[0]: (r[2] / r[1] * 100, r[1]) for r in rows}
    all_rates = [r[0] for r in rates.values()]
    m = mean(all_rates)
    sd = std_dev(all_rates)

    anomalies = []
    for inspector, (rate, total) in rates.items():
        z = zscore(rate, m, sd)
        if abs(z) >= threshold_z:
            anomalies.append({
                "type": "inspector_approval_rate",
                "severity": "high" if abs(z) >= 3 else "medium",
                "entity": inspector,
                "metric_value": round(rate, 1),
                "population_mean": round(m, 1),
                "population_std": round(sd, 1),
                "zscore": round(z, 2),
                "description": (
                    f"Inspector {inspector} has a {rate:.0f}% approval rate "
                    f"across {total} inspections (mean: {m:.0f}%, z-score: {z:.1f})"
                ),
            })

    return anomalies


def analyze_time_to_approval(
    conn: sqlite3.Connection, threshold_z: float = 2.0
) -> list[dict]:
    """Flag inspectors with unusually fast or slow approval times."""
    rows = conn.execute("""
        SELECT inspector,
               AVG(days_to_approval) as avg_days,
               COUNT(*) as total
        FROM permits
        WHERE inspector != '' AND days_to_approval IS NOT NULL
        GROUP BY inspector
        HAVING total >= 10
    """).fetchall()

    if not rows:
        return []

    times = {r[0]: (r[1], r[2]) for r in rows}
    all_times = [r[0] for r in times.values()]
    m = mean(all_times)
    sd = std_dev(all_times)

    anomalies = []
    for inspector, (avg_days, total) in times.items():
        z = zscore(avg_days, m, sd)
        if z <= -threshold_z:  # Unusually fast
            anomalies.append({
                "type": "fast_approval_time",
                "severity": "high" if abs(z) >= 3 else "medium",
                "entity": inspector,
                "metric_value": round(avg_days, 1),
                "population_mean": round(m, 1),
                "population_std": round(sd, 1),
                "zscore": round(z, 2),
                "description": (
                    f"Inspector {inspector} averages {avg_days:.0f} days to approval "
                    f"across {total} permits (mean: {m:.0f} days, z-score: {z:.1f}). "
                    f"Unusually fast."
                ),
            })

    return anomalies


def analyze_repeat_applicants(
    conn: sqlite3.Connection, threshold: int = 5
) -> list[dict]:
    """Flag applicant-inspector pairs with unusually high frequency."""
    rows = conn.execute("""
        SELECT applicant, inspector, COUNT(*) as count
        FROM permits
        WHERE applicant != '' AND inspector != ''
        GROUP BY applicant, inspector
        HAVING count >= ?
        ORDER BY count DESC
    """, (threshold,)).fetchall()

    return [
        {
            "type": "repeat_applicant",
            "severity": "medium",
            "entity": f"{r[0]} / {r[1]}",
            "metric_value": r[2],
            "description": (
                f"Applicant '{r[0]}' has {r[2]} permits assigned to inspector "
                f"'{r[1]}'. This repeat pattern may warrant review."
            ),
        }
        for r in rows
    ]


def analyze_geographic_clusters(
    conn: sqlite3.Connection, radius_km: float = 0.5
) -> list[dict]:
    """
    Flag geographic clusters of fast-tracked permits.

    TODO: Implement proper geographic clustering (DBSCAN or similar).
    This is a placeholder that checks for concentration of fast approvals.
    """
    # Placeholder -- needs proper geo library
    return []


def run_all_analyses(conn: sqlite3.Connection, config: dict) -> list[dict]:
    """Run all anomaly detection analyses."""
    anomaly_config = config.get("permits", {}).get("anomaly_detection", {})
    z_threshold = anomaly_config.get("approval_rate_zscore", 2.0)
    repeat_threshold = anomaly_config.get("repeat_applicant_threshold", 5)
    geo_radius = anomaly_config.get("geographic_cluster_radius_km", 0.5)

    all_anomalies = []
    all_anomalies.extend(analyze_inspector_approval_rates(conn, z_threshold))
    all_anomalies.extend(analyze_time_to_approval(conn, z_threshold))
    all_anomalies.extend(analyze_repeat_applicants(conn, repeat_threshold))
    all_anomalies.extend(analyze_geographic_clusters(conn, geo_radius))

    # Save to database
    for a in all_anomalies:
        conn.execute(
            """INSERT INTO anomalies (anomaly_type, severity, description, entity,
               metric_value, population_mean, population_std, zscore)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                a["type"],
                a.get("severity", "medium"),
                a["description"],
                a.get("entity", ""),
                a.get("metric_value"),
                a.get("population_mean"),
                a.get("population_std"),
                a.get("zscore"),
            ),
        )
    conn.commit()

    return all_anomalies


def main():
    parser = argparse.ArgumentParser(
        description="Permit & Inspection Analyzer"
    )
    parser.add_argument(
        "command",
        choices=["ingest", "analyze", "report"],
        help="Command to run",
    )
    parser.add_argument("--config", required=True, help="Path to city config YAML")
    parser.add_argument("--db", default=DB_NAME, help="Database file path")
    parser.add_argument("--file", help="CSV file to ingest")

    args = parser.parse_args()
    config = load_config(args.config)
    conn = init_db(args.db)

    if args.command == "ingest":
        if not args.file:
            print("Usage: permit_analyzer.py ingest --config <yaml> --file <csv>")
            return
        ingest_csv(conn, args.file)

    elif args.command == "analyze":
        anomalies = run_all_analyses(conn, config)
        if anomalies:
            print(f"\n{len(anomalies)} anomaly(ies) detected:\n")
            for a in anomalies:
                print(f"  [{a.get('severity', 'medium').upper()}] {a['description']}")
        else:
            print("No anomalies detected (or insufficient data).")

    elif args.command == "report":
        anomalies = conn.execute(
            "SELECT anomaly_type, severity, description, entity, zscore FROM anomalies ORDER BY zscore DESC"
        ).fetchall()

        total = conn.execute("SELECT COUNT(*) FROM permits").fetchone()[0]
        inspectors = conn.execute(
            "SELECT COUNT(DISTINCT inspector) FROM permits WHERE inspector != ''"
        ).fetchone()[0]

        print(f"\nPermit & Inspection Report")
        print(f"{'=' * 40}")
        print(f"Total permits: {total}")
        print(f"Unique inspectors: {inspectors}")
        print(f"Anomalies flagged: {len(anomalies)}")

        if anomalies:
            print(f"\nDetails:")
            for a in anomalies:
                z_str = f" (z={a[4]:.1f})" if a[4] else ""
                print(f"  [{a[1].upper()}] {a[2]}{z_str}")

    conn.close()


if __name__ == "__main__":
    main()
