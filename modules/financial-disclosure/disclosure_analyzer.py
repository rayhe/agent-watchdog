"""
Financial Disclosure Analyzer -- Cross-reference disclosures with votes.

Parses Form 700 filings and campaign finance reports, cross-references
against voting records and contract awards to detect potential conflicts.

Part of the Agent Watchdog project:
https://github.com/rayhe/agent-watchdog
"""

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import yaml


DB_NAME = "disclosures.db"


def load_config(config_path: str) -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def init_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS officials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            title TEXT,
            body TEXT,
            form_700_url TEXT,
            campaign_finance_id TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS income_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            official_id INTEGER NOT NULL,
            filing_year INTEGER,
            source_name TEXT NOT NULL,
            source_type TEXT,
            amount_range TEXT,
            description TEXT,
            FOREIGN KEY (official_id) REFERENCES officials(id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS investments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            official_id INTEGER NOT NULL,
            filing_year INTEGER,
            entity_name TEXT NOT NULL,
            investment_type TEXT,
            value_range TEXT,
            FOREIGN KEY (official_id) REFERENCES officials(id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS real_property (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            official_id INTEGER NOT NULL,
            filing_year INTEGER,
            address TEXT NOT NULL,
            fair_market_value_range TEXT,
            nature_of_interest TEXT,
            latitude REAL,
            longitude REAL,
            FOREIGN KEY (official_id) REFERENCES officials(id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS gifts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            official_id INTEGER NOT NULL,
            filing_year INTEGER,
            source TEXT NOT NULL,
            date TEXT,
            amount REAL,
            description TEXT,
            FOREIGN KEY (official_id) REFERENCES officials(id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS conflicts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            official_id INTEGER NOT NULL,
            conflict_type TEXT NOT NULL,
            description TEXT NOT NULL,
            vote_date TEXT,
            vote_item TEXT,
            financial_interest TEXT,
            severity TEXT DEFAULT 'medium',
            source_url TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (official_id) REFERENCES officials(id)
        )
    """)
    conn.commit()
    return conn


def seed_officials(conn: sqlite3.Connection, config: dict):
    """Seed the officials table from city config."""
    officials = config.get("disclosures", {}).get("officials", [])
    for official in officials:
        existing = conn.execute(
            "SELECT id FROM officials WHERE name = ?",
            (official["name"],)
        ).fetchone()

        if not existing:
            conn.execute(
                """INSERT INTO officials (name, title, form_700_url, campaign_finance_id)
                   VALUES (?, ?, ?, ?)""",
                (
                    official["name"],
                    official.get("title", ""),
                    official.get("form_700_url", ""),
                    official.get("campaign_finance_id", ""),
                ),
            )
    conn.commit()


# ---------- Form 700 Parsing ----------
# TODO: Implement actual PDF/HTML parsing for Form 700 filings.
# The FPPC provides filings at: https://www.fppc.ca.gov/transparency/form-700-filing.html
# Many cities also host them on their clerk's website.
#
# Form 700 has these schedules:
#   Schedule A-1: Investments (stocks, bonds, etc. >$2,000)
#   Schedule A-2: Investments (business entities, trusts)
#   Schedule B: Real property interests
#   Schedule C: Income (>$500 from any single source)
#   Schedule D: Income -- gifts (>$50)
#   Schedule E: Income -- travel payments


def parse_form_700(pdf_path: str) -> dict:
    """
    Parse a Form 700 PDF filing.

    TODO: Implement actual PDF parsing. Options:
    - Use pdfplumber or PyMuPDF for text extraction
    - Use an LLM for structured extraction from the text
    - Use OCR (Tesseract) for scanned filings

    Returns structured data from each schedule.
    """
    raise NotImplementedError(
        "Form 700 PDF parsing not yet implemented. "
        "Contributions welcome! See modules/financial-disclosure/README.md"
    )


# ---------- Conflict Detection ----------


def check_entity_match(entity_a: str, entity_b: str) -> bool:
    """
    Fuzzy match two entity names.

    TODO: Replace with proper entity resolution (dedupe, abbreviation handling,
    subsidiary matching). For now, simple case-insensitive substring match.
    """
    a = entity_a.lower().strip()
    b = entity_b.lower().strip()
    return a in b or b in a


def detect_conflicts(conn: sqlite3.Connection, votes_db_path: str = None) -> list[dict]:
    """
    Cross-reference financial disclosures with voting records.

    Checks:
    1. Did an official vote on a contract involving a disclosed income source?
    2. Did an official vote on a land use item near their real property?
    3. Did an official receive gifts from entities that later appeared in votes?
    4. Do any disclosed investments create conflicts with policy votes?
    """
    conflicts = []

    # Get all officials with their financial interests
    officials = conn.execute(
        "SELECT id, name, title FROM officials"
    ).fetchall()

    for official_id, name, title in officials:
        # Get income sources
        sources = conn.execute(
            "SELECT source_name FROM income_sources WHERE official_id = ?",
            (official_id,),
        ).fetchall()
        source_names = [s[0] for s in sources]

        # Get investments
        investments = conn.execute(
            "SELECT entity_name FROM investments WHERE official_id = ?",
            (official_id,),
        ).fetchall()
        investment_names = [i[0] for i in investments]

        # Get gift sources
        gift_sources = conn.execute(
            "SELECT source, amount FROM gifts WHERE official_id = ?",
            (official_id,),
        ).fetchall()

        # TODO: Cross-reference with votes database
        # This requires the meeting monitor database to be populated.
        # When both databases exist, check each vote item description
        # against the official's financial interests.

        all_interests = source_names + investment_names + [g[0] for g in gift_sources]

        if all_interests:
            print(f"  {name} ({title}): {len(all_interests)} financial interests to monitor")

    return conflicts


def check_gift_limits(conn: sqlite3.Connection, config: dict) -> list[dict]:
    """Check if any official exceeded the gift limit."""
    threshold = config.get("disclosures", {}).get("conflict_detection", {}).get(
        "gift_threshold", 590
    )

    violations = []

    officials = conn.execute("SELECT id, name FROM officials").fetchall()

    for official_id, name in officials:
        # Sum gifts by source within a calendar year
        rows = conn.execute(
            """SELECT source, filing_year, SUM(amount) as total
               FROM gifts
               WHERE official_id = ?
               GROUP BY source, filing_year
               HAVING total > ?""",
            (official_id, threshold),
        ).fetchall()

        for source, year, total in rows:
            violations.append({
                "official": name,
                "source": source,
                "year": year,
                "total": total,
                "limit": threshold,
                "over_by": round(total - threshold, 2),
            })

    return violations


def main():
    parser = argparse.ArgumentParser(
        description="Financial Disclosure Analyzer"
    )
    parser.add_argument(
        "command",
        choices=["seed", "analyze", "gifts", "conflicts"],
        help="Command to run",
    )
    parser.add_argument("--config", required=True, help="Path to city config YAML")
    parser.add_argument("--db", default=DB_NAME, help="Database file path")

    args = parser.parse_args()
    config = load_config(args.config)
    conn = init_db(args.db)

    if args.command == "seed":
        seed_officials(conn, config)
        count = conn.execute("SELECT COUNT(*) FROM officials").fetchone()[0]
        print(f"Seeded {count} officials from config")

    elif args.command == "analyze" or args.command == "conflicts":
        seed_officials(conn, config)
        conflicts = detect_conflicts(conn)
        if conflicts:
            print(json.dumps(conflicts, indent=2))
        else:
            print("No conflicts detected (or insufficient data).")
            print("Populate financial disclosures first, then re-run.")

    elif args.command == "gifts":
        violations = check_gift_limits(conn, config)
        if violations:
            print(f"\n{len(violations)} potential gift limit violation(s):\n")
            for v in violations:
                print(f"  {v['official']}: ${v['total']:.2f} from {v['source']} "
                      f"(limit: ${v['limit']}, over by ${v['over_by']:.2f})")
        else:
            print("No gift limit violations found.")

    conn.close()


if __name__ == "__main__":
    main()
