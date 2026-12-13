import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord import app_commands
from discord.ext import commands, tasks

from Config import ATTIVITA, SERVER_MAIN_ID

CANALE_CONTABILITA_GENERALE = 1581302199831498824


class _OraItalia(datetime.tzinfo):
    """Fuso Europe/Rome senza database esterno (ora legale UE: ultima domenica di marzo/ottobre, 01:00 UTC)."""

    @staticmethod
    def _ultima_domenica(anno, mese):
        giorno = datetime.datetime(anno, mese, 31)
        return giorno - datetime.timedelta(days=(giorno.weekday() + 1) % 7)

    def _legale(self, dt):
        naive = dt.replace(tzinfo=None)
        inizio = self._ultima_domenica(naive.year, 3).replace(hour=2)
        fine = self._ultima_domenica(naive.year, 10).replace(hour=3)
        return inizio <= naive < fine

    def utcoffset(self, dt):
        return datetime.timedelta(hours=2 if dt is not None and self._legale(dt) else 1)

    def dst(self, dt):
        return datetime.timedelta(hours=1 if dt is not None and self._legale(dt) else 0)

    def tzname(self, dt):
        return "CEST" if dt is not None and self._legale(dt) else "CET"


try:
    FUSO = ZoneInfo("Europe/Rome")
except ZoneInfoNotFoundError:
    FUSO = _OraItalia()
VENERDI = 4


def euro(cents):
    return f"€ {cents / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


class Contabilita(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.invio_settimanale.start()

    async def cog_unload(self):
        self.invio_settimanale.cancel()

    async def build_general_embed(self) -> discord.Embed:
        rows = {row["guild_id"]: row for row in await self.bot.db.totals()}
        embed = discord.Embed(title="Contabilità generale · N&O S.R.L.", color=0x176B55,
                              timestamp=discord.utils.utcnow())
        total_revenue = total_paid = total_due = 0
        for guild_id, name in ATTIVITA.items():
            row = rows.get(guild_id)
            revenue = (row["revenue"] or 0) if row else 0
            paid = (row["paid"] or 0) if row else 0
            due = (row["due"] or 0) if row else 0
            total_revenue += revenue
            total_paid += paid
            total_due += due
            embed.add_field(
                name=name,
                value=f"Fatturato: {euro(revenue)}\nTasse pagate: {euro(paid)}\nTasse da pagare: {euro(due)}",
                inline=True)
        embed.add_field(
            name="Totale N&O",
            value=f"Fatturato: {euro(total_revenue)}\nTasse pagate: {euro(total_paid)}\nTasse da pagare: {euro(total_due)}",
            inline=False)
        return embed

    async def pubblica_generale(self) -> discord.TextChannel:
        channel = self.bot.get_channel(CANALE_CONTABILITA_GENERALE)
        if channel is None:
            channel = await self.bot.fetch_channel(CANALE_CONTABILITA_GENERALE)
        await channel.send(embed=await self.build_general_embed())
        return channel

    # Ogni venerdì alle 12:00 (ora italiana, gestisce da sola ora legale/solare).
    @tasks.loop(time=datetime.time(hour=12, minute=0, tzinfo=FUSO))
    async def invio_settimanale(self):
        oggi = datetime.datetime.now(FUSO).date()
        if oggi.weekday() != VENERDI:
            return
        db = self.bot.db
        if await db.get_ticket_setting(SERVER_MAIN_ID, "contabilita_ultimo_invio") == oggi.isoformat():
            return
        try:
            await self.pubblica_generale()
        except Exception as error:
            print(f"Invio settimanale contabilità generale fallito: {type(error).__name__}: {error}")
            return
        await db.set_ticket_setting(SERVER_MAIN_ID, "contabilita_ultimo_invio", oggi.isoformat())

    @invio_settimanale.before_loop
    async def prima_dell_invio(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="contabilita_generale",
                          description="Pubblica la contabilità generale con tutte le attività")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def contabilita_generale(self, interaction: discord.Interaction):
        if interaction.guild_id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "Comando disponibile solo nel server principale N&O S.R.L.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        try:
            channel = await self.pubblica_generale()
        except discord.HTTPException:
            return await interaction.followup.send(
                "Non riesco a pubblicare nel canale della contabilità generale. "
                "Controlla che il bot possa vederlo e scrivere.", ephemeral=True)
        await interaction.followup.send(
            f"Contabilità generale pubblicata in {channel.mention}.", ephemeral=True)

    @app_commands.command(name="set_canale_contabilita", description="Imposta questo canale come destinazione report per un'attività")
    @app_commands.describe(attivita="Attività a cui associare questo canale")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def set_canale_contabilita(self, interaction: discord.Interaction, attivita: str):
        if interaction.guild_id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "Questo comando si usa solo nel server principale N&O S.R.L.", ephemeral=True)
        try:
            activity_guild_id = int(attivita)
        except ValueError:
            return await interaction.response.send_message("Seleziona un'attività valida.", ephemeral=True)
        if activity_guild_id not in ATTIVITA:
            return await interaction.response.send_message("Seleziona un'attività valida.", ephemeral=True)
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message(
                "Esegui questo comando in un canale testuale del server principale.", ephemeral=True)
        await self.bot.db.set_destination(activity_guild_id, channel.id, interaction.user.id)
        await interaction.response.send_message(
            f"Canale contabilità impostato per **{ATTIVITA[activity_guild_id]}**: {channel.mention}.", ephemeral=True)

    @set_canale_contabilita.autocomplete("attivita")
    async def activity_autocomplete(self, interaction: discord.Interaction, current: str):
        if interaction.guild_id != SERVER_MAIN_ID:
            return []
        return [app_commands.Choice(name=name, value=str(guild_id))
                for guild_id, name in ATTIVITA.items() if current.lower() in name.lower()]

    @app_commands.command(name="fatturato_s_e_o", description="Registra fatturato e calcola la tassa del 5%")
    @app_commands.describe(fatturato="Fatturato in euro", tassa_pagata="La tassa del 5% è già stata pagata?")
    @app_commands.choices(tassa_pagata=[app_commands.Choice(name="Da pagare", value="no"),
                                        app_commands.Choice(name="Pagata", value="si")])
    @app_commands.checks.has_permissions(manage_guild=True)
    async def fatturato_s_e_o(self, interaction: discord.Interaction, fatturato: app_commands.Range[float, 0, 100000000], tassa_pagata: app_commands.Choice[str]):
        guild_id = interaction.guild_id
        if guild_id not in ATTIVITA:
            return await interaction.response.send_message("Questo comando è disponibile solo nei sei server delle attività.", ephemeral=True)
        revenue_cents = round(fatturato * 100)
        tax_cents = round(revenue_cents * 0.05)
        paid = tassa_pagata.value == "si"
        dest_id = await self.bot.db.get_destination(guild_id)
        main_guild = self.bot.get_guild(SERVER_MAIN_ID)
        channel = main_guild.get_channel(dest_id) if main_guild and dest_id else None
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message(
                "Il canale contabilità non è configurato o non è accessibile. Un amministratore deve eseguire `/set_canale_contabilita` nel canale desiderato del server principale, selezionando questa attività.", ephemeral=True)
        report_id = await self.bot.db.add_report(guild_id, ATTIVITA[guild_id], revenue_cents, tax_cents, paid, interaction.user.id)
        embed = discord.Embed(title=f"Report contabile · {ATTIVITA[guild_id]}", color=0x176B55,
                              timestamp=discord.utils.utcnow())
        embed.add_field(name="Fatturato", value=euro(revenue_cents), inline=True)
        embed.add_field(name="Tassa (5%)", value=euro(tax_cents), inline=True)
        embed.add_field(name="Stato tassa", value="✅ Pagata" if paid else "🕒 Da pagare", inline=True)
        embed.set_footer(text=f"Report #{report_id} · Inserito da {interaction.user.display_name}")
        report_channels = [channel]
        if interaction.channel_id != channel.id and isinstance(interaction.channel, discord.TextChannel):
            report_channels.append(interaction.channel)
        for report_channel in report_channels:
            await report_channel.send(embed=embed)
        if len(report_channels) == 1:
            destination_text = channel.mention
        else:
            destination_text = f"{channel.mention} e {interaction.channel.mention}"
        await interaction.response.send_message(
            f"Report #{report_id} pubblicato in {destination_text}.", ephemeral=True)

    @app_commands.command(name="riepilogo_contabilita", description="Mostra il riepilogo generale N&O S.R.L.")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def riepilogo_contabilita(self, interaction: discord.Interaction):
        if interaction.guild_id != SERVER_MAIN_ID:
            return await interaction.response.send_message("Comando disponibile solo nel server principale N&O S.R.L.", ephemeral=True)
        rows = await self.bot.db.totals()
        embed = discord.Embed(title="Riepilogo contabile generale · N&O S.R.L.", color=0x176B55,
                              timestamp=discord.utils.utcnow())
        if not rows:
            embed.description = "Non ci sono ancora report registrati."
        else:
            total_revenue = total_paid = total_due = 0
            for row in rows:
                revenue, paid, due = row["revenue"] or 0, row["paid"] or 0, row["due"] or 0
                total_revenue += revenue
                total_paid += paid
                total_due += due
                embed.add_field(name=row["activity"], value=f"Fatturato: {euro(revenue)}\nTasse pagate: {euro(paid)}\nTasse da pagare: {euro(due)}", inline=True)
            embed.add_field(name="Totale N&O", value=f"Fatturato: {euro(total_revenue)}\nTasse pagate: {euro(total_paid)}\nTasse da pagare: {euro(total_due)}", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @set_canale_contabilita.error
    @fatturato_s_e_o.error
    @riepilogo_contabilita.error
    @contabilita_generale.error
    async def command_error(self, interaction, error):
        if isinstance(error, app_commands.MissingPermissions):
            message = "Serve il permesso **Gestisci server** per usare questo comando."
        else:
            message = "Si è verificato un errore. Controlla la configurazione e riprova."
            print(f"Errore comando contabilità: {type(error).__name__}: {error}")
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Contabilita(bot))
