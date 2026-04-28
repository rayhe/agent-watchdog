"""
FOIA Engine -- Automated public records request generation, tracking, and escalation.

Generates legally compliant public records requests using state-specific templates,
tracks response deadlines, and auto-escalates when agencies miss them.

Part of the Agent Watchdog project:
https://github.com/rayhe/agent-watchdog
"""

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from string import Template

import yaml


DB_NAME = "foia_requests.db"
TEMPLATES_DIR = Path(__file__).parent / "templates"


def load_config(config_path: str) -> dict:
    """Load city configuration YAML."""
    with open(config_path) as f:
        return yaml.safe_load(f)


def init_db(db_path: str) -> sqlite3.Connection:
    """Initialize the FOIA tracking database."""
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agency TEXT NOT NULL,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            state_law TEXT NOT NULL,
            date_sent TEXT NOT NULL,
            deadline TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            response_date TEXT,
            escalation_level INTEGER DEFAULT 0,
            notes TEXT,
            request_text TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS escalations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id INTEGER NOT NULL,
            level INTEGER NOT NULL,
            action TEXT NOT NULL,
            date TEXT NOT NULL,
            notes TEXT,
            FOREIGN KEY (request_id) REFERENCES requests(id)
        )
    """)
    conn.commit()
    return conn


def load_template(state_law: str) -> str:
    """Load the FOIA template for the given state."""
    template_path = TEMPLATES_DIR / f"{state_law}.md"
    if not template_path.exists():
        print(f"Warning: No template for '{state_law}', falling back to base template")
        template_path = TEMPLATES_DIR / "template-base.md"
    return template_path.read_text()


# ---------- Request category descriptions ----------
# Each category maps to a plain-English description suitable for a records request.
# TODO: Expand these. Community contributions welcome.

CATEGORY_DESCRIPTIONS = {
    "email_communications": (
        "All email communications sent or received by {officials} "
        "between {start_date} and {end_date}, including attachments. "
        "This includes emails sent via personal accounts used for public business."
    ),
    "contracts_over_threshold": (
        "All contracts, agreements, memoranda of understanding, and amendments "
        "with a total value exceeding ${threshold} entered into by {agency_name} "
        "between {start_date} and {end_date}. Include bid documents, sole-source "
        "justifications, and evaluation criteria."
    ),
    "settlement_agreements": (
        "All settlement agreements, consent decrees, and related documents "
        "entered into by {agency_name} between {start_date} and {end_date}, "
        "including the amounts paid and the claims resolved."
    ),
    "police_use_of_force": (
        "All use-of-force reports filed by officers of {agency_name} "
        "between {start_date} and {end_date}, including officer names, "
        "incident descriptions, force type, and outcome. Per SB 1421 "
        "(Penal Code § 832.7(b)), these records are subject to disclosure."
    ),
    "building_permits": (
        "All building permit applications, approvals, denials, and inspection "
        "records for {agency_name} between {start_date} and {end_date}. "
        "Include applicant name, address, permit type, assigned inspector, "
        "inspection dates, and pass/fail status."
    ),
    "code_enforcement": (
        "All code enforcement complaints received, investigations opened, "
        "citations issued, and enforcement actions taken by {agency_name} "
        "between {start_date} and {end_date}."
    ),
}


def generate_request(
    config: dict,
    category: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """
    Generate a FOIA/PRA request for the given category.

    Returns a dict with the rendered request text and metadata.
    """
    foia_config = config["foia"]
    city = config["city"]
    state_law = foia_config["state_law"]

    # Default date range: last 90 days
    if not end_date:
        end_date = datetime.now().strftime("%Y-%m-%d")
    if not start_date:
        start_date = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")

    # Get category description
    if category not in CATEGORY_DESCRIPTIONS:
        raise ValueError(
            f"Unknown category: {category}. "
            f"Available: {list(CATEGORY_DESCRIPTIONS.keys())}"
        )

    description_template = CATEGORY_DESCRIPTIONS[category]
    description = description_template.format(
        officials="all elected officials and department heads",
        start_date=start_date,
        end_date=end_date,
        threshold=foia_config.get("contract_threshold", 25000),
        agency_name=city["name"],
    )

    # Response deadline
    deadline_days = foia_config.get("response_deadline_days", 10)

    # Statute citation
    statute_map = {
        "california": "the California Public Records Act (Government Code § 7920.000 et seq.)",
        "federal": "the Freedom of Information Act (5 U.S.C. § 552)",
    }
    statute = statute_map.get(state_law, f"applicable public records law ({state_law})")

    # Deadline description
    deadline_map = {
        "california": f"{deadline_days} calendar days",
        "federal": "20 business days",
    }
    deadline_desc = deadline_map.get(state_law, f"{deadline_days} days")

    # Appeal body
    appeal_map = {
        "california": "the head of the agency or the Superior Court",
        "federal": "the head of the agency",
    }
    appeal_body = appeal_map.get(state_law, "the appropriate appellate authority")

    # Load and render template
    template_text = load_template(state_law)

    # Simple string replacement (templates use {variable} format)
    contact = city["records_contacts"].get("city_clerk", {})
    rendered = template_text.format(
        date=datetime.now().strftime("%B %d, %Y"),
        agency_name=city["name"],
        agency_address=contact.get("address", "[ADDRESS]"),
        requester_name="[YOUR NAME]",
        requester_email="[YOUR EMAIL]",
        description=description,
        format_preference=foia_config.get("default_format", "electronic"),
        fee_waiver_basis=(
            "it will contribute to public understanding of the operations "
            "and activities of the government, and is not primarily in my "
            "commercial interest"
        ),
        statute_citation=statute,
        response_deadline=deadline_desc,
        appeal_body=appeal_body,
    )

    # Calculate actual deadline date
    deadline_date = datetime.now() + timedelta(days=deadline_days)

    return {
        "category": category,
        "state_law": state_law,
        "description": description,
        "request_text": rendered,
        "date_sent": datetime.now().isoformat(),
        "deadline": deadline_date.isoformat(),
        "agency": city["name"],
    }


def save_request(conn: sqlite3.Connection, request: dict) -> int:
    """Save a generated request to the tracking database."""
    cursor = conn.execute(
        """INSERT INTO requests (agency, category, description, state_law,
           date_sent, deadline, request_text)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            request["agency"],
            request["category"],
            request["description"],
            request["state_law"],
            request["date_sent"],
            request["deadline"],
            request["request_text"],
        ),
    )
    conn.commit()
    return cursor.lastrowid


def check_overdue(conn: sqlite3.Connection) -> list[dict]:
    """Find all requests past their deadline that haven't been fulfilled."""
    now = datetime.now().isoformat()
    rows = conn.execute(
        """SELECT id, agency, category, date_sent, deadline, escalation_level
           FROM requests
           WHERE status = 'pending' AND deadline < ?
           ORDER BY deadline""",
        (now,),
    ).fetchall()

    return [
        {
            "id": r[0],
            "agency": r[1],
            "category": r[2],
            "date_sent": r[3],
            "deadline": r[4],
            "escalation_level": r[5],
            "days_overdue": (
                datetime.now() - datetime.fromisoformat(r[4])
            ).days,
        }
        for r in rows
    ]


def escalate(conn: sqlite3.Connection, request_id: int, level: int) -> str:
    """
    Escalate an overdue request.

    Levels:
      1 - Polite reminder email
      2 - Formal demand letter citing statutory deadline
      3 - Notice of intent to file complaint/lawsuit
    """
    actions = {
        1: "Sent polite reminder citing original request and deadline",
        2: "Sent formal demand letter citing statutory violation",
        3: "Sent notice of intent to file judicial complaint",
    }

    action = actions.get(level, f"Escalation level {level}")

    conn.execute(
        """INSERT INTO escalations (request_id, level, action, date)
           VALUES (?, ?, ?, ?)""",
        (request_id, level, action, datetime.now().isoformat()),
    )
    conn.execute(
        "UPDATE requests SET escalation_level = ? WHERE id = ?",
        (level, request_id),
    )
    conn.commit()

    return action


def print_status(conn: sqlite3.Connection):
    """Print status of all tracked requests."""
    rows = conn.execute(
        """SELECT id, agency, category, status, date_sent, deadline,
                  escalation_level
           FROM requests ORDER BY date_sent DESC"""
    ).fetchall()

    if not rows:
        print("No tracked requests.")
        return

    print(f"\n{'ID':>4} {'Agency':<20} {'Category':<25} {'Status':<10} "
          f"{'Sent':<12} {'Deadline':<12} {'Esc':>3}")
    print("-" * 90)

    for r in rows:
        deadline = r[5][:10] if r[5] else ""
        sent = r[4][:10] if r[4] else ""
        print(f"{r[0]:>4} {r[1]:<20} {r[2]:<25} {r[3]:<10} "
              f"{sent:<12} {deadline:<12} {r[6]:>3}")


def main():
    parser = argparse.ArgumentParser(
        description="FOIA Engine -- Public records request automation"
    )
    parser.add_argument(
        "command",
        choices=["generate", "status", "escalate", "check-overdue"],
        help="Command to run",
    )
    parser.add_argument("--config", required=True, help="Path to city config YAML")
    parser.add_argument("--category", help="Request category (for generate)")
    parser.add_argument("--start-date", help="Start date for records (YYYY-MM-DD)")
    parser.add_argument("--end-date", help="End date for records (YYYY-MM-DD)")
    parser.add_argument("--db", default=DB_NAME, help="Database file path")
    parser.add_argument("--dry-run", action="store_true", help="Print request without saving")

    args = parser.parse_args()
    config = load_config(args.config)
    conn = init_db(args.db)

    if args.command == "generate":
        if not args.category:
            print("Available categories:")
            for cat in config["foia"]["request_categories"]:
                print(f"  - {cat}")
            return

        request = generate_request(
            config, args.category, args.start_date, args.end_date
        )

        print("\n" + "=" * 60)
        print(request["request_text"])
        print("=" * 60)
        print(f"\nDeadline: {request['deadline'][:10]}")

        if not args.dry_run:
            rid = save_request(conn, request)
            print(f"Saved as request #{rid}")

    elif args.command == "status":
        print_status(conn)

    elif args.command == "check-overdue":
        overdue = check_overdue(conn)
        if not overdue:
            print("No overdue requests.")
        else:
            print(f"\n{len(overdue)} overdue request(s):\n")
            for r in overdue:
                print(f"  #{r['id']} - {r['agency']} / {r['category']}")
                print(f"    Deadline: {r['deadline'][:10]} ({r['days_overdue']} days overdue)")
                print(f"    Escalation level: {r['escalation_level']}")

    elif args.command == "escalate":
        overdue = check_overdue(conn)
        for r in overdue:
            next_level = r["escalation_level"] + 1
            if next_level <= 3:
                action = escalate(conn, r["id"], next_level)
                print(f"  #{r['id']} escalated to level {next_level}: {action}")
            else:
                print(f"  #{r['id']} already at max escalation level")

    conn.close()


if __name__ == "__main__":
    main()
