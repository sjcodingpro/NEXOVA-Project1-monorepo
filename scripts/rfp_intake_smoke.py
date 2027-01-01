"""Run the RFP intake graph on PDFs from the command line, without the API, database or queue.

    uv run python scripts/rfp_intake_smoke.py docs/rfp/rfp-requests/nexova/*.pdf

It calls the real model (RAG_BASE_URL / RAG_API_KEY / RAG_GEN_MODEL in .env) and prints the
classifier's decision and the summary Sales would see. Nothing is saved.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdfs", nargs="+", type=Path)
    args = parser.parse_args()

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    from data.pipelines.rfp_intake.graph import GRAPH

    failed = False
    for pdf in args.pdfs:
        print(f"\n=== {pdf.name}")
        with tempfile.TemporaryDirectory() as tmp:
            try:
                state = GRAPH.invoke({"pdf_path": str(pdf.resolve()), "analyses": [],
                                      "markdown_path": str(Path(tmp) / "document.md")})
            except Exception as exc:
                failed = True
                print(f"FAILED: {type(exc).__name__}: {exc}")
                continue
        keys = ("classifier", "readability", "metadata", "synthesis")
        print(json.dumps({k: state[k] for k in keys if k in state}, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
