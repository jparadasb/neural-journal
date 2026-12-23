from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.execute("""CREATE TABLE sessions(
 id uuid PRIMARY KEY, gateway text NOT NULL, device text NOT NULL, source text NOT NULL,
 created timestamptz DEFAULT now(), closed boolean DEFAULT false)""")
    op.execute("""CREATE TABLE segments(
 id uuid PRIMARY KEY, session_id uuid REFERENCES sessions ON DELETE CASCADE NOT NULL,
 ordinal integer NOT NULL, state jsonb NOT NULL, UNIQUE(session_id,ordinal))""")
    op.execute("""CREATE TABLE batches(
 id uuid PRIMARY KEY, segment_id uuid REFERENCES segments ON DELETE CASCADE NOT NULL,
 idx bigint NOT NULL, body bytea NOT NULL, gaps jsonb NOT NULL,
 received timestamptz DEFAULT now(), UNIQUE(segment_id,idx))""")


def downgrade():
    op.execute("DROP TABLE batches, segments, sessions")
