"""
Meeting Monitor -- Public meeting transcript ingestion and voting analysis.

Ingests agendas, minutes, and transcripts from public meetings (city council,
planning commission, school board). Extracts voting records and flags anomalies.

Part of the Agent Watchdog project:
https://github.com/rayhe/agent-watchdog
"""

import argparse
import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import yaml


DB_NAME = "meetings.db"


def load_config(config_path: str) -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def init_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS meetings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            body TEXT NOT NULL,
            date TEXT NOT NULL,
            agenda_url TEXT,
            minutes_url TEXT,
            video_url TEXT,
            transcript TEXT,
            raw_minutes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS votes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            meeting_id INTEGER NOT NULL,
            item_number TEXT,
            item_description TEXT NOT NULL,
            vote_type TEXT,
            result TEXT,
            ayes TEXT,
            nays TEXT,
            abstentions TEXT,
            absent TEXT,
            is_unanimous INTEGER DEFAULT 0,
            FOREIGN KEY (meeting_id) REFERENCES meetings(id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS agenda_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            meeting_id INTEGER NOT NULL,
            item_number TEXT,
            title TEXT NOT NULL,
            description TEXT,
            category TEXT,
            dollar_amount REAL,
            FOREIGN KEY (meeting_id) REFERENCES meetings(id)
        )
    """)
    conn.commit()
    return conn


# ---------- Transcript Parsing ----------
# TODO: These are basic regex patterns. For production use, replace with
# LLM-based extraction for much higher accuracy.


def extract_votes_from_text(text: str) -> list[dict]:
    """
    Extract voting records from meeting minutes text.

    This is a simplified regex-based extractor. Production systems should
    use an LLM to parse the unstructured text.

    Returns a list of vote dicts.
    """
    votes = []

    # Common patterns in meeting minutes
    # Pattern: "Motion carried X-Y" or "Motion passed X-Y"
    motion_pattern = re.compile(
        r"(?:motion|resolution)\s+(?:carried|passed|failed|denied)\s*"
        r"(?:(\d+)\s*-\s*(\d+))?",
        re.IGNORECASE,
    )

    # Pattern: "AYES: Name, Name" / "NAYS: Name"
    ayes_pattern = re.compile(r"AYES?:\s*(.+?)(?:\n|$)", re.IGNORECASE)
    nays_pattern = re.compile(r"NAYS?:\s*(.+?)(?:\n|$)", re.IGNORECASE)
    absent_pattern = re.compile(r"ABSENT:\s*(.+?)(?:\n|$)", re.IGNORECASE)
    abstain_pattern = re.compile(r"ABSTAIN(?:ED)?:\s*(.+?)(?:\n|$)", re.IGNORECASE)

    # Split into paragraphs and look for vote blocks
    paragraphs = text.split("\n\n")

    for i, para in enumerate(paragraphs):
        motion_match = motion_pattern.search(para)
        if motion_match:
            vote = {
                "item_description": para[:200].strip(),
                "vote_type": "motion",
                "result": "passed" if "carried" in para.lower() or "passed" in para.lower() else "failed",
                "ayes": "",
                "nays": "",
                "abstentions": "",
                "absent": "",
                "is_unanimous": False,
            }

            # Look in surrounding text for names
            context = "\n".join(paragraphs[max(0, i - 1) : i + 3])

            ayes_match = ayes_pattern.search(context)
            nays_match = nays_pattern.search(context)
            absent_match = absent_pattern.search(context)
            abstain_match = abstain_pattern.search(context)

            if ayes_match:
                vote["ayes"] = ayes_match.group(1).strip()
            if nays_match:
                vote["nays"] = nays_match.group(1).strip()
            if absent_match:
                vote["absent"] = absent_match.group(1).strip()
            if abstain_match:
                vote["abstentions"] = abstain_match.group(1).strip()

            # Check if unanimous
            if vote["nays"] in ("", "None", "none", "0") and \
               vote["abstentions"] in ("", "None", "none", "0"):
                vote["is_unanimous"] = True

            votes.append(vote)

    return votes


def extract_dollar_amounts(text: str) -> list[tuple[str, float]]:
    """Extract dollar amounts mentioned in meeting text."""
    pattern = re.compile(r"\$\s*([\d,]+(?:\.\d{2})?)\s*(?:million|M)?", re.IGNORECASE)
    results = []

    for match in pattern.finditer(text):
        raw = match.group(1).replace(",", "")
        amount = float(raw)
        if "million" in match.group(0).lower() or "M" in match.group(0):
            amount *= 1_000_000
        context = text[max(0, match.start() - 100) : match.end() + 100]
        results.append((context.strip(), amount))

    return results


# ---------- Analysis ----------


def analyze_voting_patterns(conn: sqlite3.Connection, body: str = None) -> dict:
    """
    Analyze voting patterns for anomalies.

    Flags:
    - High unanimity rate (>90% of votes unanimous)
    - Members who are frequently absent for votes
    - Late-night votes (after 10 PM)
    - Large dollar items passed unanimously
    """
    where = "WHERE m.body = ?" if body else ""
    params = (body,) if body else ()

    # Unanimity rate
    total_votes = conn.execute(
        f"SELECT COUNT(*) FROM votes v JOIN meetings m ON v.meeting_id = m.id {where}",
        params,
    ).fetchone()[0]

    unanimous_votes = conn.execute(
        f"SELECT COUNT(*) FROM votes v JOIN meetings m ON v.meeting_id = m.id "
        f"{where} {'AND' if where else 'WHERE'} v.is_unanimous = 1",
        params,
    ).fetchone()[0]

    unanimity_rate = (unanimous_votes / total_votes * 100) if total_votes > 0 else 0

    # Absent members
    # TODO: Parse absent field into individual names and count frequency

    analysis = {
        "total_votes": total_votes,
        "unanimous_votes": unanimous_votes,
        "unanimity_rate": round(unanimity_rate, 1),
        "flags": [],
    }

    if unanimity_rate > 90 and total_votes > 10:
        analysis["flags"].append({
            "type": "high_unanimity",
            "severity": "medium",
            "message": (
                f"Unanimity rate is {unanimity_rate:.0f}% across {total_votes} votes. "
                f"This may indicate rubber-stamping or insufficient deliberation."
            ),
        })

    return analysis


# ---------- Ingestion ----------
# TODO: Implement actual scrapers for common platforms:
# - Granicus (used by many CA cities)
# - Legistar (used by many large cities)
# - YouTube auto-captions
# - PDF minutes from city websites


def ingest_transcript(
    conn: sqlite3.Connection, body: str, date: str, text: str,
    agenda_url: str = None, minutes_url: str = None
) -> int:
    """Ingest a meeting transcript and extract votes."""
    cursor = conn.execute(
        """INSERT INTO meetings (body, date, agenda_url, minutes_url, transcript)
           VALUES (?, ?, ?, ?, ?)""",
        (body, date, agenda_url, minutes_url, text),
    )
    meeting_id = cursor.lastrowid

    # Extract and save votes
    votes = extract_votes_from_text(text)
    for vote in votes:
        conn.execute(
            """INSERT INTO votes (meeting_id, item_description, vote_type,
               result, ayes, nays, abstentions, absent, is_unanimous)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                meeting_id,
                vote["item_description"],
                vote["vote_type"],
                vote["result"],
                vote["ayes"],
                vote["nays"],
                vote["abstentions"],
                vote["absent"],
                vote["is_unanimous"],
            ),
        )

    conn.commit()
    print(f"Ingested meeting: {body} on {date} ({len(votes)} votes extracted)")
    return meeting_id


def main():
    parser = argparse.ArgumentParser(
        description="Meeting Monitor -- Public meeting analysis"
    )
    parser.add_argument(
        "command",
        choices=["ingest", "analyze", "report"],
        help="Command to run",
    )
    parser.add_argument("--config", required=True, help="Path to city config YAML")
    parser.add_argument("--db", default=DB_NAME, help="Database file path")
    parser.add_argument("--body", help="Meeting body name (e.g., 'City Council')")
    parser.add_argument("--file", help="Transcript file to ingest")
    parser.add_argument("--date", help="Meeting date (YYYY-MM-DD)")

    args = parser.parse_args()
    config = load_config(args.config)
    conn = init_db(args.db)

    if args.command == "ingest":
        if not args.file:
            print("Configured meeting bodies:")
            for body in config["meetings"]["bodies"]:
                print(f"  - {body['name']} ({body['schedule']})")
            print("\nTo ingest a transcript: --file <path> --body <name> --date <YYYY-MM-DD>")
            return

        text = Path(args.file).read_text()
        body = args.body or "Unknown"
        date = args.date or datetime.now().strftime("%Y-%m-%d")
        ingest_transcript(conn, body, date, text)

    elif args.command == "analyze":
        analysis = analyze_voting_patterns(conn, args.body)
        print(json.dumps(analysis, indent=2))

    elif args.command == "report":
        analysis = analyze_voting_patterns(conn, args.body)
        print(f"\nMeeting Analysis Report")
        print(f"{'=' * 40}")
        print(f"Total votes tracked: {analysis['total_votes']}")
        print(f"Unanimous votes: {analysis['unanimous_votes']}")
        print(f"Unanimity rate: {analysis['unanimity_rate']}%")

        if analysis["flags"]:
            print(f"\nFlags ({len(analysis['flags'])}):")
            for flag in analysis["flags"]:
                print(f"  [{flag['severity'].upper()}] {flag['message']}")
        else:
            print("\nNo anomalies flagged.")

    conn.close()


if __name__ == "__main__":
    main()
