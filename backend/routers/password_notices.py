"""Password-change notices shared by the account and admin routes (SPEC-090).

Routers never import each other; HTTP helpers both need live here, like `errors.py`.
"""

from datetime import UTC, datetime

from fastapi import BackgroundTasks, Request
from sqlalchemy.orm import Session

from backend.mailer import deliver_later
from backend.services import email_codes


def notify_password_changed(request: Request, background: BackgroundTasks, db: Session,
                            user_id: int | None, how: str) -> None:
    """SPEC-083: email the bound address after the response; mail problems never fail the change.

    `user_id` is the account whose password changed, found the way the change found it.
    """
    mailer = request.app.state.mailer
    if mailer is not None and user_id is not None:
        email_codes.notify_password_changed(db, user_id, how, send=deliver_later(mailer, background.add_task),
                                            when=datetime.now(UTC))
