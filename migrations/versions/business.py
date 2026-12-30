"""Business records are additive. Keep the incident ledger intact."""

from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    for query in """
create table biz_connections(id text primary key,run_id text not null references runs,org text not null,alias text not null,revision integer default 1,status text default 'connected',paused integer default 0,graph_revision integer default 0,grants_json text default '[]',contact text,reason text default '',lease real default 0,due real default 0,unique(run_id,alias));
create table biz_graphs(cid references biz_connections,revision integer,graph_json text,created text,primary key(cid,revision));
create table biz_resources(cid references biz_connections,external text,id text unique,available integer,revision integer,primary key(cid,external));
create table biz_goals(id text primary key,cid references biz_connections,metric text,units text,target integer,priority integer,direction text,revision integer default 1,active integer default 0,mode text default 'preview',policy text,actor text,expires real,streak integer default 0,cooldown integer default 0,last_input text,last_seen text);
create unique index biz_active on biz_goals(cid) where active=1;
create table biz_samples(id text primary key,cid references biz_connections,created text,reading_json text,kind text);
create index biz_recent on biz_samples(cid,created);
create table biz_flows(id text primary key,cid references biz_connections,gid references biz_goals,state text,reason text,plan_json text,created text,updated text);
create table biz_operations(id text primary key,cid references biz_connections,fid references biz_flows,checkpoint_json text,request_json text,receipt_json text,status text,inverse integer,started real,unique(fid,inverse));
create unique index biz_writer on biz_operations(cid) where status='pending';
create table biz_checks(id text primary key,op references biz_operations unique,evidence_json text,passed integer,reason text,created text);
create table biz_rewards(op primary key references biz_operations,bucket text,reward integer,created text,delta real);
create index biz_history on biz_rewards(bucket);
create table biz_state(cid primary key references biz_connections,revision integer,data_json text);
create table biz_receipts(cid references biz_connections,op text,request_json text,result_json text,primary key(cid,op))
""".split(";"):
        op.execute(query.strip())


def downgrade():
    raise RuntimeError("Disable v2 and restore a matched backup on an isolated store.")
