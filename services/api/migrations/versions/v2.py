from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.execute("""CREATE TABLE gateways(
 id text PRIMARY KEY, seen timestamptz, state jsonb NOT NULL DEFAULT '{}',
 command text, command_at timestamptz)""")
    op.execute("""CREATE TABLE activities(
 id uuid PRIMARY KEY, kind text NOT NULL, started timestamptz NOT NULL,
 ended timestamptz, created timestamptz DEFAULT now())""")
    op.execute("""CREATE TABLE activity_chunks(
 activity_id uuid REFERENCES activities ON DELETE CASCADE NOT NULL,
 idx integer NOT NULL, body bytea NOT NULL, received timestamptz DEFAULT now(),
 PRIMARY KEY(activity_id,idx))""")


def downgrade():
    op.execute("DROP TABLE activity_chunks, activities, gateways")
