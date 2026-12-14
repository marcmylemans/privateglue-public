import os
import secrets
from backend.models.users import User
from backend.extensions import db
from werkzeug.security import generate_password_hash

def initialize_default_users():
    if User.query.count() > 0:
        return

    created = []

    admin_user = os.getenv("PG_ADMIN_USERNAME")
    admin_pass = os.getenv("PG_ADMIN_PASSWORD")
    demo_user = os.getenv("PG_DEMO_USERNAME")
    demo_pass = os.getenv("PG_DEMO_PASSWORD")

    if admin_user and admin_pass:
        user = User(username=admin_user, password_hash=generate_password_hash(admin_pass), role="admin")
        db.session.add(user)
        created.append(admin_user)
    elif admin_user and os.getenv("PG_ADMIN_SETUP") == "link":
        # Hosted instances: the admin exists from the start, so nobody can claim the
        # instance by being the first visitor. The password is random and never shown;
        # the admin chooses their own through the one-time link (backend/utils/setup_link.py).
        user = User(username=admin_user, password_hash=generate_password_hash(secrets.token_urlsafe(48)),
                    role="admin")
        db.session.add(user)
        created.append(admin_user)

    if demo_user and demo_pass:
        user = User(username=demo_user, password_hash=generate_password_hash(demo_pass), role="editor")
        db.session.add(user)
        created.append(demo_user)

    if created:
        db.session.commit()
        print(f"[INIT] Created default user(s): {', '.join(created)}")
