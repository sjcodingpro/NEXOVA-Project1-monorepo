"""One RFP through the three parts with the real model and simulated approvals. No API, queue or PostgreSQL.

    uv run python scripts/rfp_e2e.py                                   # Vantex, the formal RFP
    uv run python scripts/rfp_e2e.py docs/rfp/rfp-requests/nexova/nexova-request-2.pdf
    uv run python scripts/rfp_e2e.py --changes "capacitacion=Offer hybrid sessions as the first option"

It uses a temporary SQLite database, needs RAG_API_KEY in .env, and prints the approvals, the trace and
the final document. The same path with a scripted model is tests/pipelines/test_rfp_e2e.py.
"""
import argparse
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEFAULT = ROOT / "docs" / "rfp" / "rfp-requests" / "nexova" / "nexova-request-1.pdf"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdf", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--changes", help="department=what to change, asked for before approving")
    parser.add_argument("--save", type=Path, help="also write the final document here")
    args = parser.parse_args()
    asked = dict([args.changes.split("=", 1)]) if args.changes else {}

    import os

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    from sqlmodel import Session, create_engine

    from data.pipelines.rfp_intake import service as intake
    from data.pipelines.rfp_intake.briefing import DEPARTMENTS
    from data.pipelines.rfp_intake.models import create_tables
    from data.pipelines.rfp_produce import service as produce
    from data.pipelines.rfp_response import service as response

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["RFP_RAW_DIR"] = f"{tmp}/raw"
        engine = create_engine(f"sqlite:///{tmp}/rfp.db", connect_args={"timeout": 30})
        create_tables(engine)

        def sections():
            with Session(engine) as session:
                return {s.department_id: s for s in intake.get_ticket(session, ticket_id)[2]}

        def jobs(departments):
            """What the Celery worker does: one job per department, at the same time."""
            while departments:
                with ThreadPoolExecutor() as pool:
                    more = pool.map(lambda d: produce.advance(ticket_id, d, engine, f"e2e-{d}"), departments)
                    departments = sorted({d for found in more for d in found})

        def decide(department, decision, **reason):
            revision = sections()[department].revisions
            with Session(engine) as session:
                produce.decide(session, ticket_id, department, revision, decision, DEPARTMENTS[department].owner, **reason)
            print(f"{DEPARTMENTS[department].owner}: {decision} {reason or ''}")
            jobs([department])

        with Session(engine) as session:
            ticket_id = intake.create_ticket(session, args.pdf.read_bytes(), args.pdf.name).ticket_id
        print(f"=== {args.pdf.name} -> ticket {ticket_id}\nPart 1:", intake.run_intake(ticket_id, engine))
        with Session(engine) as session:
            if session.get(intake.Ticket, ticket_id).status != "intake_complete":
                print("Not an RFP, or not readable: nothing to approve.")
                return 1
            response.claim(session, ticket_id)
        print("Part 2:", response.run_response(ticket_id, engine))
        with Session(engine) as session:
            departments = produce.open_approvals(session, ticket_id)
        jobs(departments)
        for department in reversed(departments):
            if department in asked:
                decide(department, "request_changes", requested_changes=asked[department])
            if sections()[department].approval_status == "pending":
                decide(department, "approve")

        with Session(engine) as session:
            ticket, document = session.get(intake.Ticket, ticket_id), produce.get_document(session, ticket_id)
            print("Part 3:", ticket.status, "\nStatuses:", " -> ".join(e["status"] for e in ticket.status_history))
            for a in ticket.arbitrations or []:
                print("Arbitration:", a["conflict_id"], "|", a["arbiter"], "|", *a["next"])
            print("\nTrace:")
            for e in produce.get_trace(session, ticket_id):
                print(f"{e.ts:%H:%M:%S} {e.duration_ms:>6} ms  {e.agent:<22}{e.department or '':<14}{e.outcome}")
            if document:
                print(f"\n{document.content}")
                if args.save:
                    args.save.write_text(document.content, encoding="utf-8")
        engine.dispose()
    return 0 if document else 1


if __name__ == "__main__":
    sys.exit(main())
