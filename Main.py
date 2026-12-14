import os
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from Core.db import Database
from Web.server import start_web
from Config import ATTIVITA, SERVER_MAIN_ID

load_dotenv()


COGS = ("contabilita", "ticket", "chi_siamo", "status", "benvenuto")


class ContabilitaBot(commands.Bot):
    async def load_cogs(self):
        # Trova i file in Cogs/ ignorando maiuscole/minuscole: su Windows "Ticket.py" e
        # "ticket.py" sono uguali, su Linux (Render) no.
        files = {f.stem.lower(): f.stem for f in (Path(__file__).parent / "Cogs").glob("*.py")}
        for name in COGS:
            if name not in files:
                raise RuntimeError(f"File Cogs/{name}.py non trovato")
            await self.load_extension(f"Cogs.{files[name]}")

    async def setup_hook(self):
        database_url = os.getenv("DATABASE_URL")
        if not database_url:
            raise RuntimeError("Imposta DATABASE_URL (stringa di connessione di Neon)")
        self.db = Database(database_url)
        await self.db.open()
        self.web_runner = await start_web(self)
        await self.load_cogs()
        commands = {command.name: command for command in self.tree.get_commands()}
        activity_command_names = {"fatturato_s_e_o"}
        for guild_id in [SERVER_MAIN_ID, *ATTIVITA.keys()]:
            guild = discord.Object(id=guild_id)
            self.tree.clear_commands(guild=guild)
            allowed_names = (set(commands) - activity_command_names
                             if guild_id == SERVER_MAIN_ID
                             else activity_command_names)
            for name in allowed_names:
                command = commands.get(name)
                if command is not None:
                    self.tree.add_command(command, guild=guild, override=True)
            try:
                await self.tree.sync(guild=guild)
            except discord.Forbidden as error:
                print(f"Sync comandi saltata per il server {guild_id}: accesso negato. "
                      "Controlla che il bot sia nel server e sia stato invitato con "
                      "lo scope applications.commands.")
                print(f"Dettaglio Discord: {error}")

    async def close(self):
        if getattr(self, "web_runner", None):
            await self.web_runner.cleanup()
        if hasattr(self, "db"):
            await self.db.close()
        await super().close()


intents = discord.Intents.default()
# Serve per leggere il testo dei messaggi (es. nei transcript dei ticket).
# Va attivato anche nel Developer Portal -> Bot -> Message Content Intent.
intents.message_content = True
# Serve per on_member_join / on_member_remove (benvenuto e arrivederci).
# Va attivato anche nel Developer Portal -> Bot -> Server Members Intent.
intents.members = True
bot = ContabilitaBot(command_prefix="!", intents=intents)


@bot.event
async def on_ready():
    print(f"N&O Contabilità online: {bot.user}")


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("Imposta DISCORD_TOKEN nel file .env")
    bot.run(token)