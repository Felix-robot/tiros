"""add phase 6 learning to rank

Revision ID: f7c9d1e52a40
Revises: e6b4a8d73c21
"""

from alembic import op

revision = "f7c9d1e52a40"
down_revision = "e6b4a8d73c21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE ranking_training_dataset (
            id UUID PRIMARY KEY,
            version VARCHAR(64) NOT NULL UNIQUE,
            feature_schema_version VARCHAR(64) NOT NULL,
            feature_schema_hash VARCHAR(64) NOT NULL,
            content_hash VARCHAR(64) NOT NULL UNIQUE,
            cutoff_at TIMESTAMPTZ NOT NULL,
            row_count INTEGER NOT NULL CHECK (row_count >= 0),
            query_count INTEGER NOT NULL CHECK (query_count >= 0),
            positive_count INTEGER NOT NULL CHECK (positive_count >= 0),
            rows JSON NOT NULL,
            created_by UUID NOT NULL REFERENCES "user"(id),
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE UNIQUE INDEX ix_ranking_training_dataset_version
            ON ranking_training_dataset (version);
        CREATE INDEX ix_ranking_training_dataset_feature_schema_version
            ON ranking_training_dataset (feature_schema_version);
        CREATE INDEX ix_ranking_training_dataset_feature_schema_hash
            ON ranking_training_dataset (feature_schema_hash);
        CREATE INDEX ix_ranking_training_dataset_cutoff_at
            ON ranking_training_dataset (cutoff_at);
        CREATE INDEX ix_ranking_training_dataset_created_by
            ON ranking_training_dataset (created_by);

        CREATE TABLE ranking_model_version (
            id UUID PRIMARY KEY,
            version VARCHAR(64) NOT NULL UNIQUE,
            training_dataset_id UUID NOT NULL REFERENCES ranking_training_dataset(id),
            feature_schema_version VARCHAR(64) NOT NULL,
            feature_schema_hash VARCHAR(64) NOT NULL,
            artifact_uri VARCHAR(1024) NOT NULL,
            artifact_hash VARCHAR(64) NOT NULL,
            mlflow_run_id VARCHAR(128) NOT NULL UNIQUE,
            mlflow_model_version VARCHAR(64),
            parameters JSON NOT NULL,
            metrics JSON NOT NULL,
            slice_metrics JSON NOT NULL,
            gate_status VARCHAR(32) NOT NULL,
            status VARCHAR(32) NOT NULL,
            created_by UUID NOT NULL REFERENCES "user"(id),
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE UNIQUE INDEX ix_ranking_model_version_version
            ON ranking_model_version (version);
        CREATE INDEX ix_ranking_model_version_training_dataset_id
            ON ranking_model_version (training_dataset_id);
        CREATE UNIQUE INDEX ix_ranking_model_version_mlflow_run_id
            ON ranking_model_version (mlflow_run_id);
        CREATE INDEX ix_ranking_model_version_gate_status
            ON ranking_model_version (gate_status);
        CREATE INDEX ix_ranking_model_version_status
            ON ranking_model_version (status);
        CREATE INDEX ix_ranking_model_version_created_by
            ON ranking_model_version (created_by);

        CREATE TABLE ranking_deployment (
            id UUID PRIMARY KEY,
            environment VARCHAR(32) NOT NULL UNIQUE,
            mode VARCHAR(32) NOT NULL,
            active_model_id UUID REFERENCES ranking_model_version(id),
            traffic_percentage INTEGER NOT NULL CHECK (
                traffic_percentage >= 0 AND traffic_percentage <= 100
            ),
            version INTEGER NOT NULL CHECK (version >= 1),
            updated_by UUID NOT NULL REFERENCES "user"(id),
            updated_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX ix_ranking_deployment_mode ON ranking_deployment (mode);
        CREATE INDEX ix_ranking_deployment_active_model_id
            ON ranking_deployment (active_model_id);
        CREATE INDEX ix_ranking_deployment_updated_by
            ON ranking_deployment (updated_by);

        CREATE TABLE ranking_deployment_event (
            id UUID PRIMARY KEY,
            deployment_id UUID NOT NULL REFERENCES ranking_deployment(id),
            action VARCHAR(32) NOT NULL,
            from_state JSON NOT NULL,
            to_state JSON NOT NULL,
            reason VARCHAR(500) NOT NULL,
            actor_id UUID NOT NULL REFERENCES "user"(id),
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX ix_ranking_deployment_event_deployment_id
            ON ranking_deployment_event (deployment_id);
        CREATE INDEX ix_ranking_deployment_event_action
            ON ranking_deployment_event (action);
        CREATE INDEX ix_ranking_deployment_event_actor_id
            ON ranking_deployment_event (actor_id);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE ranking_deployment_event;
        DROP TABLE ranking_deployment;
        DROP TABLE ranking_model_version;
        DROP TABLE ranking_training_dataset;
        """
    )
