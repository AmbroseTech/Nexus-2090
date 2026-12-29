"""google sign-in"""

import secrets

import sqlalchemy as sa
from alembic import op

from nexus.security import hash_password

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("google_sub", sa.String(length=255), nullable=True))
    op.create_unique_constraint("users_google_sub_key", "users", ["google_sub"])
    op.alter_column("users", "password_hash", existing_type=sa.Text(), nullable=True)


def downgrade() -> None:
    # Keep Google accounts and their missions. A random password locks sign-in until the downgrade is reversed.
    locked = sa.text("UPDATE users SET password_hash = :h WHERE password_hash IS NULL")
    op.execute(locked.bindparams(h=hash_password(secrets.token_urlsafe(32))))
    op.alter_column("users", "password_hash", existing_type=sa.Text(), nullable=False)
    op.drop_constraint("users_google_sub_key", "users", type_="unique")
    op.drop_column("users", "google_sub")
