"""add community profiles and capability scope

Revision ID: c10d7e4f8a22
Revises: b72a901d4e31
"""

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "c10d7e4f8a22"
down_revision = "b72a901d4e31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "community_profile_projection",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("headline", sa.String(length=255), nullable=True),
        sa.Column("bio", sa.String(length=5000), nullable=True),
        sa.Column("skills", sa.JSON(), nullable=False),
        sa.Column("interests", sa.JSON(), nullable=False),
        sa.Column("availability", sa.JSON(), nullable=False),
        sa.Column("location_scope", sa.JSON(), nullable=False),
        sa.Column("shared_fields", sa.JSON(), nullable=False),
        sa.Column("approved_summary", sa.String(length=5000), nullable=True),
        sa.Column("source_profile_version", sa.Integer(), nullable=True),
        sa.Column("source_memory_ids", sa.JSON(), nullable=False),
        sa.Column("consent_version", sa.Integer(), nullable=False),
        sa.Column(
            "valid_until", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True
        ),
        sa.Column(
            "created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False
        ),
        sa.Column(
            "updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False
        ),
        sa.Column("revoked_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("community_id", "user_id"),
    )
    op.create_index(
        op.f("ix_community_profile_projection_community_id"),
        "community_profile_projection",
        ["community_id"],
    )
    op.create_index(
        op.f("ix_community_profile_projection_status"),
        "community_profile_projection",
        ["status"],
    )
    op.create_index(
        op.f("ix_community_profile_projection_user_id"),
        "community_profile_projection",
        ["user_id"],
    )

    op.create_table(
        "community_profile_projection_version",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("projection_id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("change_type", sa.String(length=32), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False
        ),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(
            ["projection_id"], ["community_profile_projection.id"]
        ),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("projection_id", "version"),
    )
    op.create_index(
        op.f("ix_community_profile_projection_version_community_id"),
        "community_profile_projection_version",
        ["community_id"],
    )
    op.create_index(
        op.f("ix_community_profile_projection_version_projection_id"),
        "community_profile_projection_version",
        ["projection_id"],
    )
    op.create_index(
        op.f("ix_community_profile_projection_version_user_id"),
        "community_profile_projection_version",
        ["user_id"],
    )

    op.add_column("circle", sa.Column("community_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_circle_community_id_community",
        "circle",
        "community",
        ["community_id"],
        ["id"],
    )
    op.create_index(op.f("ix_circle_community_id"), "circle", ["community_id"])

    op.add_column("offer", sa.Column("community_id", sa.Uuid(), nullable=True))
    op.add_column(
        "offer",
        sa.Column(
            "kind", sa.String(length=32), server_default="SERVICE", nullable=False
        ),
    )
    op.add_column(
        "offer",
        sa.Column(
            "source", sa.String(length=32), server_default="MANUAL", nullable=False
        ),
    )
    op.add_column("offer", sa.Column("projection_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_offer_community_id_community",
        "offer",
        "community",
        ["community_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_offer_projection_id_community_profile_projection",
        "offer",
        "community_profile_projection",
        ["projection_id"],
        ["id"],
    )
    op.create_index(op.f("ix_offer_community_id"), "offer", ["community_id"])
    op.create_index(op.f("ix_offer_kind"), "offer", ["kind"])
    op.create_index(op.f("ix_offer_projection_id"), "offer", ["projection_id"])
    op.alter_column("offer", "kind", server_default=None)
    op.alter_column("offer", "source", server_default=None)


def downgrade() -> None:
    op.drop_index(op.f("ix_offer_projection_id"), table_name="offer")
    op.drop_index(op.f("ix_offer_kind"), table_name="offer")
    op.drop_index(op.f("ix_offer_community_id"), table_name="offer")
    op.drop_constraint(
        "fk_offer_projection_id_community_profile_projection",
        "offer",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_offer_community_id_community", "offer", type_="foreignkey"
    )
    op.drop_column("offer", "projection_id")
    op.drop_column("offer", "source")
    op.drop_column("offer", "kind")
    op.drop_column("offer", "community_id")
    op.drop_index(op.f("ix_circle_community_id"), table_name="circle")
    op.drop_constraint(
        "fk_circle_community_id_community", "circle", type_="foreignkey"
    )
    op.drop_column("circle", "community_id")
    op.drop_table("community_profile_projection_version")
    op.drop_table("community_profile_projection")
