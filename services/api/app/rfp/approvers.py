"""Which account decides for each department.

The BRIEFING names the owners; RFP_APPROVERS in .env says which account each of them signs in with:

    RFP_APPROVERS=seleccion:javier@example.com,capacitacion:elena@example.com,soporte:roberto@example.com

A department that isn't listed can't be approved by anybody.
"""
import os


def approver_of(department: str) -> str | None:
    """The account's email in lower case, or None."""
    for entry in os.environ.get("RFP_APPROVERS", "").split(","):
        name, _, email = entry.partition(":")
        if name.strip() == department and email.strip():
            return email.strip().lower()
    return None
