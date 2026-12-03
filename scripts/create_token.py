"""Mint a development JWT signed with JWT_SECRET (stand-in for an identity provider).

python scripts/create_token.py --user alice --tenant acme --roles editor --groups finance
"""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Environment, get_settings
from app.core.security import create_access_token


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--user", default="alice")
    p.add_argument("--tenant", default="acme")
    p.add_argument("--roles", default="editor", help="comma-separated: viewer,editor,admin")
    p.add_argument("--groups", default="", help="comma-separated group ids")
    p.add_argument("--ttl-hours", type=float, default=8)
    args = p.parse_args()
    settings = get_settings()
    if settings.environment is Environment.PRODUCTION:
        raise SystemExit("refusing to mint tokens in production; use the identity provider")
    print(
        create_access_token(
            settings,
            user_id=args.user,
            tenant_id=args.tenant,
            roles=[r for r in args.roles.split(",") if r],
            groups=[g for g in args.groups.split(",") if g],
            ttl=timedelta(hours=args.ttl_hours),
        )
    )


if __name__ == "__main__":
    main()
