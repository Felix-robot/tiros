"""add phase3 search and phase4 memory

Revision ID: c4f8a1d92e77
Revises: a870dec2d349
Create Date: 2026-11-22
"""

from alembic import op

revision = "c4f8a1d92e77"
down_revision = "a870dec2d349"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        """
        CREATE TABLE agent_definition (
            id UUID PRIMARY KEY, name VARCHAR(64) NOT NULL,
            version VARCHAR(64) NOT NULL, status VARCHAR(32) NOT NULL,
            prompt_version VARCHAR(64) NOT NULL, tool_schema_hash VARCHAR(64) NOT NULL,
            model_settings JSON, policy_config JSON,
            created_at TIMESTAMPTZ NOT NULL, published_at TIMESTAMPTZ,
            UNIQUE (name, version)
        );
        CREATE INDEX ix_agent_definition_name ON agent_definition (name);
        CREATE INDEX ix_agent_definition_status ON agent_definition (status);

        CREATE TABLE model_inference_metric (
            id UUID PRIMARY KEY, model_type VARCHAR(32) NOT NULL,
            model_version VARCHAR(128) NOT NULL, status VARCHAR(32) NOT NULL,
            latency_ms INTEGER NOT NULL, batch_size INTEGER NOT NULL,
            fallback_used BOOLEAN NOT NULL, error_code VARCHAR(64),
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX ix_model_inference_metric_model_type ON model_inference_metric (model_type);
        CREATE INDEX ix_model_inference_metric_status ON model_inference_metric (status);

        CREATE TABLE agent_definition_evaluation (
            id UUID PRIMARY KEY,
            definition_id UUID NOT NULL REFERENCES agent_definition(id),
            suite_version VARCHAR(64) NOT NULL, safety_passed BOOLEAN NOT NULL,
            tool_accuracy DOUBLE PRECISION NOT NULL,
            task_completion_rate DOUBLE PRECISION NOT NULL,
            metrics JSON, passed BOOLEAN NOT NULL, created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX ix_agent_definition_evaluation_definition_id
            ON agent_definition_evaluation (definition_id);

        CREATE TABLE search_embedding (
            id UUID PRIMARY KEY, resource_type VARCHAR(32) NOT NULL,
            resource_id UUID NOT NULL, owner_id UUID NOT NULL REFERENCES "user"(id),
            text_hash VARCHAR(64) NOT NULL, model_version VARCHAR(128) NOT NULL,
            template_version VARCHAR(64) NOT NULL, embedding vector(1024) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            UNIQUE (resource_type, resource_id, text_hash, model_version)
        );
        CREATE INDEX ix_search_embedding_owner_id ON search_embedding (owner_id);
        CREATE INDEX ix_search_embedding_resource_id ON search_embedding (resource_id);
        CREATE INDEX ix_search_embedding_resource_type ON search_embedding (resource_type);
        CREATE INDEX ix_search_embedding_text_hash ON search_embedding (text_hash);
        CREATE INDEX ix_search_embedding_hnsw ON search_embedding
            USING hnsw (embedding vector_cosine_ops);

        CREATE TABLE agent_session_summary (
            id UUID PRIMARY KEY,
            session_id UUID NOT NULL REFERENCES agent_session(id),
            owner_id UUID NOT NULL REFERENCES "user"(id), version INTEGER NOT NULL,
            from_seq INTEGER NOT NULL, to_seq INTEGER NOT NULL, summary TEXT NOT NULL,
            generator_version VARCHAR(64) NOT NULL, created_at TIMESTAMPTZ NOT NULL,
            UNIQUE (session_id, version)
        );
        CREATE INDEX ix_agent_session_summary_owner_id ON agent_session_summary (owner_id);
        CREATE INDEX ix_agent_session_summary_session_id ON agent_session_summary (session_id);

        CREATE TABLE request_patch_proposal (
            id UUID PRIMARY KEY, owner_id UUID NOT NULL REFERENCES "user"(id),
            request_id UUID NOT NULL REFERENCES demand_request(id), base_version INTEGER NOT NULL,
            feedback_text TEXT NOT NULL, patch JSON NOT NULL, status VARCHAR(32) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL, decided_at TIMESTAMPTZ
        );
        CREATE INDEX ix_request_patch_proposal_owner_id ON request_patch_proposal (owner_id);
        CREATE INDEX ix_request_patch_proposal_request_id ON request_patch_proposal (request_id);
        CREATE INDEX ix_request_patch_proposal_status ON request_patch_proposal (status);

        CREATE TABLE match_run_event (
            id UUID PRIMARY KEY, match_run_id UUID NOT NULL REFERENCES match_run(id),
            seq INTEGER NOT NULL, event_type VARCHAR(64) NOT NULL, payload JSON,
            created_at TIMESTAMPTZ NOT NULL, UNIQUE (match_run_id, seq)
        );
        CREATE INDEX ix_match_run_event_event_type ON match_run_event (event_type);
        CREATE INDEX ix_match_run_event_match_run_id ON match_run_event (match_run_id);

        CREATE TABLE assistant_artifact (
            id UUID PRIMARY KEY, owner_id UUID NOT NULL REFERENCES "user"(id),
            connection_id UUID REFERENCES connection(id), artifact_type VARCHAR(32) NOT NULL,
            status VARCHAR(32) NOT NULL, content JSON NOT NULL, evidence JSON,
            contains_contact_data BOOLEAN NOT NULL, generator_version VARCHAR(64) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL, confirmed_at TIMESTAMPTZ
        );
        CREATE INDEX ix_assistant_artifact_artifact_type ON assistant_artifact (artifact_type);
        CREATE INDEX ix_assistant_artifact_owner_id ON assistant_artifact (owner_id);
        CREATE INDEX ix_assistant_artifact_status ON assistant_artifact (status);

        CREATE TABLE outcome_followup (
            id UUID PRIMARY KEY, connection_id UUID NOT NULL REFERENCES connection(id),
            owner_id UUID NOT NULL REFERENCES "user"(id), status VARCHAR(32) NOT NULL,
            outcome VARCHAR(64), notes TEXT, due_at TIMESTAMPTZ,
            completed_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL,
            UNIQUE (connection_id, owner_id)
        );
        CREATE INDEX ix_outcome_followup_connection_id ON outcome_followup (connection_id);
        CREATE INDEX ix_outcome_followup_owner_id ON outcome_followup (owner_id);
        CREATE INDEX ix_outcome_followup_status ON outcome_followup (status);
        """
    )
    op.execute(
        """
        ALTER TABLE agent_run ADD COLUMN max_model_calls INTEGER;
        ALTER TABLE agent_run ADD COLUMN max_tool_calls INTEGER;
        ALTER TABLE agent_run ADD COLUMN max_total_tokens INTEGER;
        ALTER TABLE agent_run ADD COLUMN max_estimated_cost DOUBLE PRECISION;
        ALTER TABLE agent_run ADD COLUMN deadline_at TIMESTAMPTZ;
        UPDATE agent_run SET max_model_calls = 8, max_tool_calls = 12,
            max_total_tokens = 32000, max_estimated_cost = 1.0;
        ALTER TABLE agent_run ALTER COLUMN max_model_calls SET NOT NULL;
        ALTER TABLE agent_run ALTER COLUMN max_tool_calls SET NOT NULL;
        ALTER TABLE agent_run ALTER COLUMN max_total_tokens SET NOT NULL;
        ALTER TABLE agent_run ALTER COLUMN max_estimated_cost SET NOT NULL;

        ALTER TABLE memory_item ADD COLUMN subject_type VARCHAR(32);
        ALTER TABLE memory_item ADD COLUMN subject_id UUID;
        ALTER TABLE memory_item ADD COLUMN valid_from TIMESTAMPTZ;
        UPDATE memory_item SET subject_type = 'SELF';
        ALTER TABLE memory_item ALTER COLUMN subject_type SET NOT NULL;
        CREATE INDEX ix_memory_item_subject_id ON memory_item (subject_id);

        ALTER TABLE memory_proposal ADD COLUMN source_type VARCHAR(32);
        ALTER TABLE memory_proposal ADD COLUMN source_id UUID;
        ALTER TABLE memory_proposal ADD COLUMN subject_type VARCHAR(32);
        ALTER TABLE memory_proposal ADD COLUMN subject_id UUID;
        ALTER TABLE memory_proposal ADD COLUMN visibility_scope VARCHAR(32);
        ALTER TABLE memory_proposal ADD COLUMN valid_from TIMESTAMPTZ;
        ALTER TABLE memory_proposal ADD COLUMN valid_until TIMESTAMPTZ;
        ALTER TABLE memory_proposal ADD COLUMN conflict_memory_ids JSON;
        UPDATE memory_proposal SET source_type = 'AGENT', subject_type = 'SELF',
            visibility_scope = 'PRIVATE', conflict_memory_ids = '[]'::json;
        ALTER TABLE memory_proposal ALTER COLUMN source_type SET NOT NULL;
        ALTER TABLE memory_proposal ALTER COLUMN subject_type SET NOT NULL;
        ALTER TABLE memory_proposal ALTER COLUMN visibility_scope SET NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE outcome_followup;
        DROP TABLE assistant_artifact;
        DROP TABLE match_run_event;
        DROP TABLE request_patch_proposal;
        DROP TABLE agent_session_summary;
        DROP TABLE search_embedding;
        DROP TABLE agent_definition_evaluation;
        DROP TABLE model_inference_metric;
        DROP TABLE agent_definition;
        ALTER TABLE agent_run DROP COLUMN deadline_at;
        ALTER TABLE agent_run DROP COLUMN max_estimated_cost;
        ALTER TABLE agent_run DROP COLUMN max_total_tokens;
        ALTER TABLE agent_run DROP COLUMN max_tool_calls;
        ALTER TABLE agent_run DROP COLUMN max_model_calls;
        DROP INDEX ix_memory_item_subject_id;
        ALTER TABLE memory_item DROP COLUMN valid_from;
        ALTER TABLE memory_item DROP COLUMN subject_id;
        ALTER TABLE memory_item DROP COLUMN subject_type;
        ALTER TABLE memory_proposal DROP COLUMN conflict_memory_ids;
        ALTER TABLE memory_proposal DROP COLUMN valid_until;
        ALTER TABLE memory_proposal DROP COLUMN valid_from;
        ALTER TABLE memory_proposal DROP COLUMN visibility_scope;
        ALTER TABLE memory_proposal DROP COLUMN subject_id;
        ALTER TABLE memory_proposal DROP COLUMN subject_type;
        ALTER TABLE memory_proposal DROP COLUMN source_id;
        ALTER TABLE memory_proposal DROP COLUMN source_type;
        """
    )
