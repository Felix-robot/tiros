"""align phase 6 unique indexes

Revision ID: a8d2f4c61b73
Revises: f7c9d1e52a40
"""

from alembic import op

revision = "a8d2f4c61b73"
down_revision = "f7c9d1e52a40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ranking_training_dataset_version_key",
        "ranking_training_dataset",
        type_="unique",
    )
    op.drop_constraint(
        "ranking_model_version_version_key",
        "ranking_model_version",
        type_="unique",
    )
    op.drop_constraint(
        "ranking_model_version_mlflow_run_id_key",
        "ranking_model_version",
        type_="unique",
    )


def downgrade() -> None:
    op.create_unique_constraint(
        "ranking_model_version_mlflow_run_id_key",
        "ranking_model_version",
        ["mlflow_run_id"],
    )
    op.create_unique_constraint(
        "ranking_model_version_version_key",
        "ranking_model_version",
        ["version"],
    )
    op.create_unique_constraint(
        "ranking_training_dataset_version_key",
        "ranking_training_dataset",
        ["version"],
    )
