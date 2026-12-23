from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.execute("""CREATE TABLE health_days(
 day date NOT NULL, origin text NOT NULL, body bytea NOT NULL,
 updated timestamptz DEFAULT now(), PRIMARY KEY(day,origin))""")
    op.execute("""CREATE TABLE health_events(
 kind text NOT NULL, started timestamptz NOT NULL, origin text NOT NULL,
 body bytea NOT NULL, PRIMARY KEY(kind,started,origin))""")
    op.execute("""CREATE TABLE health_syncs(
 origin text PRIMARY KEY, received timestamptz NOT NULL, report jsonb NOT NULL)""")


def downgrade():
    op.execute("DROP TABLE health_days, health_events, health_syncs")
