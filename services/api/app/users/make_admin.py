"""Make an existing account an active admin, from the server. No API route can create the first one.

    uv run python -m app.users.make_admin ana@nexova.com                          (from services/api)
    docker compose exec backend .venv/bin/python -m app.users.make_admin ana@nexova.com
"""
import sys

from app.users import service
from app.users.models import Role


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    user = service.get_user_by_email(argv[0])
    if user is None:
        print("No account has that email. Register it first.", file=sys.stderr)
        return 1
    service.update_user(user["id"], role=Role.ADMIN, is_active=True)
    print(f"User {user['id']} is now an active admin.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
