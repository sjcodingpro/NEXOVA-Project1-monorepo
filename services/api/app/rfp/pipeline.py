"""Loads data/pipelines/rfp_intake, rfp_response and rfp_produce, which live outside services/api. No agent logic here."""
import os
import sys
from pathlib import Path

# Locally the repo root is 4 folders up; in Docker it's mounted and named by RAG_REPO_ROOT.
_PARENTS = Path(__file__).resolve().parents
_REPO_ROOT = Path(os.environ.get("RAG_REPO_ROOT") or (_PARENTS[4] if len(_PARENTS) > 4 else "/nonexistent"))


def intake_service():
    """Imported on first use, so a missing data/ folder can't stop the whole API from starting."""
    if str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))
    from data.pipelines.rfp_intake import service
    return service


def response_service():
    intake_service()  # puts the repo root on the path
    from data.pipelines.rfp_response import service
    return service


def produce_service():
    intake_service()
    from data.pipelines.rfp_produce import service
    return service


def init_rfp_db(engine) -> None:
    """Create the RFP tables in Supabase if they don't exist yet."""
    intake_service()
    from data.pipelines.rfp_intake.models import create_tables
    from data.pipelines.rfp_produce.checkpointer import create_checkpoint_tables
    create_tables(engine)
    create_checkpoint_tables(engine)
