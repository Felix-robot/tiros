"""add phase 5 pilot analytics

Revision ID: d5e7b2c41f90
Revises: c4f8a1d92e77
"""

from alembic import op

revision = "d5e7b2c41f90"
down_revision = "c4f8a1d92e77"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE judgment_set (
            id UUID PRIMARY KEY,
            version VARCHAR(64) NOT NULL UNIQUE,
            status VARCHAR(32) NOT NULL,
            cases JSON NOT NULL,
            content_hash VARCHAR(64) NOT NULL UNIQUE,
            created_by UUID NOT NULL REFERENCES "user"(id),
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX ix_judgment_set_version ON judgment_set (version);
        CREATE INDEX ix_judgment_set_status ON judgment_set (status);
        CREATE INDEX ix_judgment_set_created_by ON judgment_set (created_by);

        CREATE TABLE offline_evaluation_run (
            id UUID PRIMARY KEY,
            judgment_set_id UUID NOT NULL REFERENCES judgment_set(id),
            algorithm_version VARCHAR(64) NOT NULL,
            baseline_version VARCHAR(64) NOT NULL,
            config_hash VARCHAR(64) NOT NULL,
            baseline_metrics JSON NOT NULL,
            candidate_metrics JSON NOT NULL,
            slice_metrics JSON NOT NULL,
            passed BOOLEAN NOT NULL,
            created_by UUID NOT NULL REFERENCES "user"(id),
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX ix_offline_evaluation_run_judgment_set_id
            ON offline_evaluation_run (judgment_set_id);
        CREATE INDEX ix_offline_evaluation_run_algorithm_version
            ON offline_evaluation_run (algorithm_version);
        CREATE INDEX ix_offline_evaluation_run_config_hash
            ON offline_evaluation_run (config_hash);
        CREATE INDEX ix_offline_evaluation_run_passed
            ON offline_evaluation_run (passed);
        CREATE INDEX ix_offline_evaluation_run_created_by
            ON offline_evaluation_run (created_by);

        CREATE TABLE experiment_assignment (
            id UUID PRIMARY KEY,
            experiment_key VARCHAR(64) NOT NULL,
            user_id UUID NOT NULL REFERENCES "user"(id),
            variant VARCHAR(32) NOT NULL,
            assigned_at TIMESTAMPTZ NOT NULL,
            UNIQUE (experiment_key, user_id)
        );
        CREATE INDEX ix_experiment_assignment_experiment_key
            ON experiment_assignment (experiment_key);
        CREATE INDEX ix_experiment_assignment_user_id
            ON experiment_assignment (user_id);
        CREATE INDEX ix_experiment_assignment_variant
            ON experiment_assignment (variant);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE experiment_assignment;
        DROP TABLE offline_evaluation_run;
        DROP TABLE judgment_set;
        """
    )
