import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg


def _prepare_dsn(url: str) -> tuple[str, bool]:
    """Pulisce l'URL di Neon: toglie i parametri che asyncpg non capisce
    (channel_binding, sslmode) e dice se serve SSL."""
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    sslmode = query.pop("sslmode", "require")
    query.pop("channel_binding", None)
    dsn = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
    return dsn, sslmode != "disable"


class Database:
    def __init__(self, url):
        self.url = url
        self.pool = None

    async def open(self):
        dsn, use_ssl = _prepare_dsn(self.url)
        self.pool = await asyncpg.create_pool(
            dsn,
            ssl="require" if use_ssl else None,
            min_size=1,
            max_size=5,
            command_timeout=30,
            # Neon sospende le connessioni inattive: le rinnoviamo prima.
            max_inactive_connection_lifetime=240,
            # Compatibile anche con l'endpoint "pooled" (pgbouncer) di Neon.
            statement_cache_size=0,
        )
        await self.pool.execute("""
            CREATE TABLE IF NOT EXISTS destinations (
                guild_id BIGINT PRIMARY KEY,
                channel_id BIGINT NOT NULL,
                configured_by BIGINT NOT NULL,
                configured_at TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
            );
            CREATE TABLE IF NOT EXISTS reports (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                guild_id BIGINT NOT NULL,
                activity TEXT NOT NULL,
                revenue_cents BIGINT NOT NULL CHECK(revenue_cents >= 0),
                tax_cents BIGINT NOT NULL CHECK(tax_cents >= 0),
                tax_paid SMALLINT NOT NULL CHECK(tax_paid IN (0,1)),
                user_id BIGINT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
            );
            CREATE TABLE IF NOT EXISTS ticket_settings (
                guild_id BIGINT NOT NULL,
                setting_key TEXT NOT NULL,
                setting_value TEXT NOT NULL,
                PRIMARY KEY (guild_id, setting_key)
            );
            CREATE TABLE IF NOT EXISTS tickets (
                channel_id BIGINT PRIMARY KEY,
                guild_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                claimed_by BIGINT,
                priority TEXT NOT NULL DEFAULT 'normale',
                created_at TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
                closed_at TIMESTAMP
            );
        """)

    # Helper generici (usati anche dal sito web). Placeholder: $1, $2, ...
    async def fetch(self, sql, *args):
        return await self.pool.fetch(sql, *args)

    async def fetchrow(self, sql, *args):
        return await self.pool.fetchrow(sql, *args)

    async def fetchval(self, sql, *args):
        return await self.pool.fetchval(sql, *args)

    async def execute(self, sql, *args):
        return await self.pool.execute(sql, *args)

    async def set_destination(self, guild_id, channel_id, user_id):
        await self.execute("""INSERT INTO destinations(guild_id, channel_id, configured_by)
            VALUES($1,$2,$3) ON CONFLICT(guild_id) DO UPDATE SET
            channel_id=excluded.channel_id, configured_by=excluded.configured_by,
            configured_at=(now() AT TIME ZONE 'utc')""", guild_id, channel_id, user_id)

    async def get_destination(self, guild_id):
        return await self.fetchval("SELECT channel_id FROM destinations WHERE guild_id=$1", guild_id)

    async def add_report(self, guild_id, activity, revenue_cents, tax_cents, tax_paid, user_id):
        return await self.fetchval("""INSERT INTO reports
            (guild_id,activity,revenue_cents,tax_cents,tax_paid,user_id)
            VALUES($1,$2,$3,$4,$5,$6) RETURNING id""",
            guild_id, activity, revenue_cents, tax_cents, int(tax_paid), user_id)

    async def totals(self):
        return await self.fetch("""SELECT guild_id, activity, COUNT(*) AS reports,
            SUM(revenue_cents)::BIGINT AS revenue,
            COALESCE(SUM(CASE WHEN tax_paid=1 THEN tax_cents ELSE 0 END), 0)::BIGINT AS paid,
            COALESCE(SUM(CASE WHEN tax_paid=0 THEN tax_cents ELSE 0 END), 0)::BIGINT AS due
            FROM reports GROUP BY guild_id, activity ORDER BY activity""")

    async def set_ticket_setting(self, guild_id, key, value):
        await self.execute("""INSERT INTO ticket_settings(guild_id,setting_key,setting_value)
            VALUES($1,$2,$3) ON CONFLICT(guild_id,setting_key) DO UPDATE SET
            setting_value=excluded.setting_value""", guild_id, key, str(value))

    async def get_ticket_setting(self, guild_id, key, default=None):
        value = await self.fetchval(
            "SELECT setting_value FROM ticket_settings WHERE guild_id=$1 AND setting_key=$2",
            guild_id, key)
        return value if value is not None else default

    async def count_open_tickets(self, guild_id, user_id, kind):
        return await self.fetchval("""SELECT COUNT(*) FROM tickets
            WHERE guild_id=$1 AND user_id=$2 AND kind=$3 AND status='open'""",
            guild_id, user_id, kind)

    async def create_ticket(self, channel_id, guild_id, user_id, kind):
        await self.execute("""INSERT INTO tickets(channel_id,guild_id,user_id,kind)
            VALUES($1,$2,$3,$4)""", channel_id, guild_id, user_id, kind)

    async def get_ticket(self, channel_id):
        return await self.fetchrow("SELECT * FROM tickets WHERE channel_id=$1", channel_id)

    async def claim_ticket(self, channel_id, user_id):
        status = await self.execute("""UPDATE tickets SET claimed_by=$1
            WHERE channel_id=$2 AND status='open' AND claimed_by IS NULL""",
            user_id, channel_id)
        return status == "UPDATE 1"

    async def set_ticket_priority(self, channel_id, priority):
        await self.execute("UPDATE tickets SET priority=$1 WHERE channel_id=$2 AND status='open'",
                           priority, channel_id)

    async def close_ticket(self, channel_id):
        await self.execute("""UPDATE tickets SET status='closed', closed_at=(now() AT TIME ZONE 'utc')
            WHERE channel_id=$1 AND status='open'""", channel_id)

    async def close(self):
        if self.pool:
            await self.pool.close()
