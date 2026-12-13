import os

import aiosqlite


class Database:
    def __init__(self, path):
        self.path = path
        self.conn = None

    async def open(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA foreign_keys = ON")
        await self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS destinations (
                guild_id INTEGER PRIMARY KEY,
                channel_id INTEGER NOT NULL,
                configured_by INTEGER NOT NULL,
                configured_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                activity TEXT NOT NULL,
                revenue_cents INTEGER NOT NULL CHECK(revenue_cents >= 0),
                tax_cents INTEGER NOT NULL CHECK(tax_cents >= 0),
                tax_paid INTEGER NOT NULL CHECK(tax_paid IN (0,1)),
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS ticket_settings (
                guild_id INTEGER NOT NULL,
                setting_key TEXT NOT NULL,
                setting_value TEXT NOT NULL,
                PRIMARY KEY (guild_id, setting_key)
            );
            CREATE TABLE IF NOT EXISTS tickets (
                channel_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                claimed_by INTEGER,
                priority TEXT NOT NULL DEFAULT 'normale',
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                closed_at TEXT
            );
        """)
        await self.conn.commit()

    async def set_destination(self, guild_id, channel_id, user_id):
        await self.conn.execute("""INSERT INTO destinations(guild_id, channel_id, configured_by)
            VALUES(?,?,?) ON CONFLICT(guild_id) DO UPDATE SET
            channel_id=excluded.channel_id, configured_by=excluded.configured_by,
            configured_at=datetime('now')""", (guild_id, channel_id, user_id))
        await self.conn.commit()

    async def get_destination(self, guild_id):
        cur = await self.conn.execute("SELECT channel_id FROM destinations WHERE guild_id=?", (guild_id,))
        row = await cur.fetchone()
        return row["channel_id"] if row else None

    async def add_report(self, guild_id, activity, revenue_cents, tax_cents, tax_paid, user_id):
        cur = await self.conn.execute("""INSERT INTO reports
            (guild_id,activity,revenue_cents,tax_cents,tax_paid,user_id)
            VALUES(?,?,?,?,?,?)""", (guild_id, activity, revenue_cents, tax_cents, int(tax_paid), user_id))
        await self.conn.commit()
        return cur.lastrowid

    async def totals(self):
        cur = await self.conn.execute("""SELECT guild_id, activity, COUNT(*) AS reports,
            SUM(revenue_cents) AS revenue,
            SUM(CASE WHEN tax_paid=1 THEN tax_cents ELSE 0 END) AS paid,
            SUM(CASE WHEN tax_paid=0 THEN tax_cents ELSE 0 END) AS due
            FROM reports GROUP BY guild_id, activity ORDER BY activity""")
        return await cur.fetchall()

    async def set_ticket_setting(self, guild_id, key, value):
        await self.conn.execute("""INSERT INTO ticket_settings(guild_id,setting_key,setting_value)
            VALUES(?,?,?) ON CONFLICT(guild_id,setting_key) DO UPDATE SET
            setting_value=excluded.setting_value""", (guild_id, key, str(value)))
        await self.conn.commit()

    async def get_ticket_setting(self, guild_id, key, default=None):
        cur = await self.conn.execute(
            "SELECT setting_value FROM ticket_settings WHERE guild_id=? AND setting_key=?",
            (guild_id, key),
        )
        row = await cur.fetchone()
        return row["setting_value"] if row else default

    async def count_open_tickets(self, guild_id, user_id, kind):
        cur = await self.conn.execute("""SELECT COUNT(*) AS count FROM tickets
            WHERE guild_id=? AND user_id=? AND kind=? AND status='open'""",
            (guild_id, user_id, kind))
        row = await cur.fetchone()
        return row["count"]

    async def create_ticket(self, channel_id, guild_id, user_id, kind):
        await self.conn.execute("""INSERT INTO tickets(channel_id,guild_id,user_id,kind)
            VALUES(?,?,?,?)""", (channel_id, guild_id, user_id, kind))
        await self.conn.commit()

    async def get_ticket(self, channel_id):
        cur = await self.conn.execute("SELECT * FROM tickets WHERE channel_id=?", (channel_id,))
        return await cur.fetchone()

    async def claim_ticket(self, channel_id, user_id):
        cur = await self.conn.execute("""UPDATE tickets SET claimed_by=?
            WHERE channel_id=? AND status='open' AND claimed_by IS NULL""",
            (user_id, channel_id))
        await self.conn.commit()
        return cur.rowcount == 1

    async def set_ticket_priority(self, channel_id, priority):
        await self.conn.execute("UPDATE tickets SET priority=? WHERE channel_id=? AND status='open'",
                                (priority, channel_id))
        await self.conn.commit()

    async def close_ticket(self, channel_id):
        await self.conn.execute("""UPDATE tickets SET status='closed', closed_at=datetime('now')
            WHERE channel_id=? AND status='open'""", (channel_id,))
        await self.conn.commit()

    async def close(self):
        if self.conn:
            await self.conn.close()
