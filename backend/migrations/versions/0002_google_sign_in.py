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
    if sa.inspect(op.get_bind()).has_table("google_identities"):
        op.execute(
            "UPDATE users SET google_sub = g.google_sub, "
            "password_hash = CASE WHEN g.passwordless THEN NULL ELSE users.password_hash END "
            "FROM google_identities g WHERE g.user_id = users.id"
        )
        op.drop_table("google_identities")


def downgrade() -> None:
    # Google identities wait in a side table so that upgrading again restores them. Until then, accounts
    # without a password are locked by a random one.
    op.execute(
        "CREATE TABLE google_identities AS SELECT id AS user_id, google_sub, password_hash IS NULL AS passwordless "
        "FROM users WHERE google_sub IS NOT NULL"
    )
    locked = sa.text("UPDATE users SET password_hash = :h WHERE password_hash IS NULL")
    op.execute(locked.bindparams(h=hash_password(secrets.token_urlsafe(32))))
    op.alter_column("users", "password_hash", existing_type=sa.Text(), nullable=False)
    op.drop_constraint("users_google_sub_key", "users", type_="unique")
    op.drop_column("users", "google_sub")
