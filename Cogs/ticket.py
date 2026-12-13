import html
import io
import re
import unicodedata

import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import Button, ChannelSelect, Modal, Select, TextInput, View

from Config import SERVER_MAIN_ID


KINDS = {
    "richiesta_bonus": "Richiesta Bonus",
    "contesta_direzione": "Contesta La Tua Direzione",
    "segnalazione": "Segnalazione",
    "parla_partner": "Parla Con I Partner",
    "altro": "Altro",
}
FORM_FIELDS = {
    "richiesta_bonus": [
        ("Bonus richiesto", "Indica il bonus o l'importo richiesto"),
        ("Motivazione", "Spiega perché richiedi il bonus"),
    ],
    "contesta_direzione": [
        ("Direzione", "Indica la direzione interessata"),
        ("Motivazione", "Descrivi la contestazione e aggiungi eventuali dettagli"),
    ],
    "segnalazione": [
        ("Persona o attività", "Chi o quale attività vuoi segnalare?"),
        ("Segnalazione", "Descrivi i fatti e aggiungi eventuali prove"),
    ],
    "parla_partner": [
        ("Oggetto", "Di cosa vuoi parlare con i Partner?"),
        ("Messaggio", "Scrivi qui il tuo messaggio"),
    ],
    "altro": [("Richiesta", "Descrivi la richiesta")],
}


def slug(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value.lower()).strip("-")
    return value[:40] or "utente"


def category_key(kind: str) -> str:
    return f"ticket_category:{kind}"


async def is_staff(interaction: discord.Interaction) -> bool:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    if interaction.user.guild_permissions.manage_guild:
        return True
    db = interaction.client.db
    ticket = await db.get_ticket(interaction.channel_id) if interaction.channel_id else None
    channel_category = getattr(interaction.channel, "category", None)
    categories = []
    if ticket and isinstance(channel_category, discord.CategoryChannel):
        categories.append(channel_category)
    else:
        for kind in KINDS:
            category_id = await db.get_ticket_setting(interaction.guild_id, category_key(kind))
            category = interaction.guild.get_channel(int(category_id or 0))
            if isinstance(category, discord.CategoryChannel):
                categories.append(category)
    return any(
        role != interaction.guild.default_role
        and category.overwrites_for(role).view_channel is True
        for category in categories
        for role in interaction.user.roles
    )


class TicketSetupView(View):
    """Procedura guidata: una categoria per ogni tipo di ticket, poi log e limite."""

    def __init__(self, bot, step: int = 0):
        super().__init__(timeout=600)
        self.bot = bot
        self.kinds = list(KINDS)
        self.step = step
        self.total = len(self.kinds) + 2
        self.build()

    def build(self):
        self.clear_items()
        if self.step < len(self.kinds):
            self.add_item(KindCategorySelect(self.kinds[self.step]))
        elif self.step == len(self.kinds):
            self.add_item(TicketLogSelect())
        elif self.step == len(self.kinds) + 1:
            self.add_item(TicketLimitSelect())

    async def status_text(self, guild: discord.Guild) -> str:
        db = self.bot.db
        lines = ["**Configurazione ticket N&O S.R.L.**"]
        if self.step < len(self.kinds):
            kind = self.kinds[self.step]
            lines.append(
                f"Passo {self.step + 1}/{self.total} · Seleziona la categoria dove si "
                f"aprono i ticket **{KINDS[kind]}**."
            )
        elif self.step == len(self.kinds):
            lines.append(f"Passo {self.step + 1}/{self.total} · Seleziona il **Canale Log Unico**.")
        elif self.step == len(self.kinds) + 1:
            lines.append(
                f"Passo {self.step + 1}/{self.total} · Seleziona il **Limite Ticket Aperti "
                "Per Categoria**."
            )
        else:
            lines.append("✅ Configurazione completata.")
        lines.append("")
        for kind, name in KINDS.items():
            category_id = await db.get_ticket_setting(guild.id, category_key(kind))
            category = guild.get_channel(int(category_id or 0))
            text = category.mention if isinstance(category, discord.CategoryChannel) else "—"
            lines.append(f"{name}: {text}")
        log_id = await db.get_ticket_setting(guild.id, "ticket_log")
        log_channel = guild.get_channel(int(log_id or 0))
        limit = await db.get_ticket_setting(guild.id, "ticket_limit")
        lines.append(
            "Canale Log Unico: "
            + (log_channel.mention if isinstance(log_channel, discord.TextChannel) else "—")
        )
        lines.append(f"Limite Ticket Aperti Per Categoria: {f'**{limit}**' if limit else '—'}")
        if self.step >= self.total:
            lines.append("\nI ruoli che vedono i ticket vengono ereditati dai permessi di ciascuna categoria.")
        return "\n".join(lines)

    async def advance(self, interaction: discord.Interaction):
        self.step += 1
        self.build()
        if self.step >= self.total:
            self.stop()
        await interaction.response.edit_message(
            content=await self.status_text(interaction.guild), view=self
        )


class KindCategorySelect(ChannelSelect):
    def __init__(self, kind: str):
        super().__init__(
            channel_types=[discord.ChannelType.category],
            placeholder=f"Categoria per {KINDS[kind]}",
        )
        self.kind = kind

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild_id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "Configurazione disponibile solo nel server principale.", ephemeral=True
            )
        category = self.values[0]
        if not isinstance(category, discord.CategoryChannel):
            category = interaction.guild.get_channel(category.id)
        if not isinstance(category, discord.CategoryChannel):
            return await interaction.response.send_message(
                "Seleziona una categoria Discord valida.", ephemeral=True
            )
        await interaction.client.db.set_ticket_setting(
            interaction.guild_id, category_key(self.kind), category.id
        )
        await self.view.advance(interaction)


class TicketLogSelect(ChannelSelect):
    def __init__(self):
        super().__init__(
            channel_types=[discord.ChannelType.text],
            placeholder="Canale Log Unico",
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild_id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "Configurazione disponibile solo nel server principale.", ephemeral=True
            )
        channel = interaction.guild.get_channel(self.values[0].id)
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message(
                "Seleziona un canale testuale valido.", ephemeral=True
            )
        await interaction.client.db.set_ticket_setting(
            interaction.guild_id, "ticket_log", channel.id
        )
        await self.view.advance(interaction)


class TicketLimitSelect(Select):
    def __init__(self):
        super().__init__(
            placeholder="Limite Ticket Aperti Per Categoria",
            options=[discord.SelectOption(label=str(n), value=str(n)) for n in range(1, 11)],
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild_id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "Configurazione disponibile solo nel server principale.", ephemeral=True
            )
        await interaction.client.db.set_ticket_setting(
            interaction.guild_id, "ticket_limit", self.values[0]
        )
        await self.view.advance(interaction)


class TicketForm(Modal):
    def __init__(self, kind: str):
        super().__init__(title=f"Ticket {KINDS[kind]}")
        self.kind = kind
        for label, placeholder in FORM_FIELDS[kind]:
            self.add_item(
                TextInput(
                    label=label,
                    placeholder=placeholder,
                    style=(discord.TextStyle.paragraph if len(placeholder) > 25
                           else discord.TextStyle.short),
                    max_length=700,
                    required=True,
                )
            )

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild or guild.id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "I ticket sono disponibili solo nel server principale N&O S.R.L.",
                ephemeral=True,
            )

        db = interaction.client.db
        category_id = await db.get_ticket_setting(guild.id, category_key(self.kind))
        category = guild.get_channel(int(category_id or 0))
        if not isinstance(category, discord.CategoryChannel):
            return await interaction.response.send_message(
                f"Categoria ticket {KINDS[self.kind]} non configurata. Usa `/ticket setup`.",
                ephemeral=True,
            )

        open_count = await db.count_open_tickets(guild.id, interaction.user.id, self.kind)
        limit = int(await db.get_ticket_setting(guild.id, "ticket_limit", "1"))
        if open_count >= limit:
            return await interaction.response.send_message(
                f"Hai già raggiunto il limite di {limit} ticket aperti per questa categoria.",
                ephemeral=True,
            )

        overwrites = category.overwrites.copy()
        overwrites[interaction.user] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True
        )
        if guild.me:
            overwrites[guild.me] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True,
                manage_channels=True,
            )

        channel_name = f"{self.kind}-{slug(interaction.user.display_name)}"[:100]
        await interaction.response.defer(ephemeral=True)
        try:
            ticket_channel = await guild.create_text_channel(
                channel_name, category=category, overwrites=overwrites,
                topic=f"Ticket {KINDS[self.kind]} · proprietario {interaction.user.id}",
            )
        except discord.Forbidden:
            return await interaction.followup.send(
                "Non ho i permessi per creare ticket in quella categoria.", ephemeral=True
            )

        try:
            await db.create_ticket(
                ticket_channel.id, guild.id, interaction.user.id, self.kind
            )
            report = discord.Embed(
                title=f"🎫 Ticket {KINDS[self.kind]}",
                description=f"Aperto da {interaction.user.mention}",
                color=0x176B55,
                timestamp=discord.utils.utcnow(),
            )
            if guild.icon:
                report.set_thumbnail(url=guild.icon.url)
            for item in self.children:
                report.add_field(name=item.label, value=item.value, inline=False)
            await ticket_channel.send(
                embed=report,
                view=TicketControls(),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception:
            await db.close_ticket(ticket_channel.id)
            await ticket_channel.delete(reason="Errore durante l'inizializzazione del ticket")
            raise

        await interaction.followup.send(
            f"Ticket creato: {ticket_channel.mention}", ephemeral=True
        )


class TicketButton(Button):
    def __init__(self, kind: str):
        super().__init__(
            label=KINDS[kind], style=discord.ButtonStyle.primary,
            custom_id=f"no:ticket:open:{kind}",
        )
        self.kind = kind

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild_id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "I ticket sono disponibili solo nel server principale.", ephemeral=True
            )
        await interaction.response.send_modal(TicketForm(self.kind))


class TicketPanel(View):
    def __init__(self):
        super().__init__(timeout=None)
        for kind in KINDS:
            self.add_item(TicketButton(kind))


class Claim(Button):
    def __init__(self):
        super().__init__(
            label="Prendi in gestione", emoji="🛠️", style=discord.ButtonStyle.success,
            custom_id="no:ticket:claim",
        )

    async def callback(self, interaction: discord.Interaction):
        if not await is_staff(interaction):
            return await interaction.response.send_message(
                "Solo lo staff può prendere in gestione il ticket.", ephemeral=True
            )
        ticket = await interaction.client.db.get_ticket(interaction.channel_id)
        if not ticket or ticket["status"] != "open":
            return await interaction.response.send_message(
                "Questo canale non è un ticket aperto.", ephemeral=True
            )
        claimed = await interaction.client.db.claim_ticket(
            interaction.channel_id, interaction.user.id
        )
        if not claimed:
            current = ticket["claimed_by"]
            return await interaction.response.send_message(
                f"Ticket già preso in gestione da <@{current}>." if current
                else "Non è stato possibile prendere in gestione il ticket.",
                ephemeral=True,
            )
        if interaction.message.embeds:
            embed = interaction.message.embeds[0]
            embed.add_field(name="🛠️ Preso in gestione da", value=interaction.user.mention,
                            inline=False)
            await interaction.response.edit_message(embed=embed, view=self.view)
        else:
            await interaction.response.send_message(
                f"Ticket preso in gestione da {interaction.user.mention}."
            )


class Close(Button):
    def __init__(self):
        super().__init__(
            label="Chiudi ticket", emoji="🔒", style=discord.ButtonStyle.danger,
            custom_id="no:ticket:close",
        )

    async def callback(self, interaction: discord.Interaction):
        db = interaction.client.db
        ticket = await db.get_ticket(interaction.channel_id)
        if not ticket or ticket["status"] != "open":
            return await interaction.response.send_message(
                "Ticket non registrato o già chiuso.", ephemeral=True
            )
        is_owner = interaction.user.id == ticket["user_id"]
        if not is_owner and not await is_staff(interaction):
            return await interaction.response.send_message(
                "Solo il proprietario o lo staff può chiudere il ticket.", ephemeral=True
            )

        await interaction.response.defer(ephemeral=True)
        channel = interaction.channel
        lines = []
        async for message in channel.history(limit=None, oldest_first=True):
            content = html.escape(message.content or "")
            attachments = " ".join(
                f'<a href="{html.escape(a.url, quote=True)}">allegato</a>'
                for a in message.attachments
            )
            lines.append(
                f"<p><b>{html.escape(str(message.author))}</b> "
                f"{message.created_at.isoformat()}: {content} {attachments}</p>"
            )
        transcript = (
            "<!doctype html><meta charset=\"utf-8\"><title>Transcript</title>"
            f"<h1>{html.escape(channel.name)}</h1>" + "".join(lines)
        )
        transcript_file = discord.File(
            io.BytesIO(transcript.encode("utf-8")),
            filename=f"transcript-{channel.id}.html",
        )
        log_id = await db.get_ticket_setting(interaction.guild_id, "ticket_log")
        log_channel = interaction.guild.get_channel(int(log_id or 0))
        if not isinstance(log_channel, discord.TextChannel):
            return await interaction.followup.send(
                "Il canale log dei ticket non è configurato o non è accessibile. "
                "Il ticket è rimasto aperto.", ephemeral=True
            )
        log_embed = discord.Embed(title="🔒 Ticket chiuso", color=0xD9534F)
        log_embed.add_field(name="Ticket", value=f"`{channel.name}`", inline=True)
        log_embed.add_field(name="Proprietario", value=f"<@{ticket['user_id']}>", inline=True)
        log_embed.add_field(name="Chiuso da", value=interaction.user.mention, inline=True)
        log_embed.add_field(name="Messaggi nel transcript", value=f"`{len(lines)}`", inline=True)
        try:
            await log_channel.send(embed=log_embed, file=transcript_file)
        except discord.HTTPException as error:
            return await interaction.followup.send(
                f"Non posso salvare il transcript nel canale log ({error}). Il ticket è rimasto aperto.",
                ephemeral=True,
            )
        await db.close_ticket(channel.id)
        await interaction.followup.send("Ticket chiuso; transcript salvato.", ephemeral=True)
        await channel.delete(reason=f"Ticket chiuso da {interaction.user}")


class TicketControls(View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(Claim())
        self.add_item(Close())


class Ticket(commands.GroupCog, group_name="ticket",
              group_description="Configurazione e gestione dei ticket"):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(TicketPanel())
        self.bot.add_view(TicketControls())

    @app_commands.command(name="setup", description="Configura i ticket dal menu interattivo")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def setup_ticket(self, interaction: discord.Interaction):
        if interaction.guild_id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "La configurazione dei ticket è disponibile solo nel server principale.",
                ephemeral=True,
            )
        setup_view = TicketSetupView(self.bot)
        await interaction.response.send_message(
            content=await setup_view.status_text(interaction.guild),
            view=setup_view,
            ephemeral=True,
        )

    @app_commands.command(name="aggiungi", description="Aggiunge una persona al ticket corrente")
    async def add_user(self, interaction: discord.Interaction, utente: discord.Member):
        if not await self._get_staff_ticket(interaction):
            return
        await interaction.channel.set_permissions(
            utente, view_channel=True, send_messages=True, read_message_history=True
        )
        await interaction.response.send_message(f"{utente.mention} aggiunto al ticket.", ephemeral=True)

    @app_commands.command(name="rimuovi", description="Rimuove una persona dal ticket corrente")
    async def remove_user(self, interaction: discord.Interaction, utente: discord.Member):
        ticket = await self._get_staff_ticket(interaction)
        if not ticket:
            return
        if utente.id == ticket["user_id"]:
            return await interaction.response.send_message(
                "Non puoi rimuovere il proprietario del ticket.", ephemeral=True
            )
        await interaction.channel.set_permissions(utente, overwrite=None)
        await interaction.response.send_message(f"{utente.mention} rimosso dal ticket.", ephemeral=True)

    @app_commands.command(name="rinomina", description="Rinomina il ticket corrente")
    async def rename(self, interaction: discord.Interaction, nome: str):
        if not await self._get_staff_ticket(interaction):
            return
        await interaction.channel.edit(name=slug(nome))
        await interaction.response.send_message("Ticket rinominato.", ephemeral=True)

    @app_commands.command(name="priorita", description="Imposta la priorità del ticket corrente")
    @app_commands.choices(livello=[
        app_commands.Choice(name="Bassa", value="bassa"),
        app_commands.Choice(name="Normale", value="normale"),
        app_commands.Choice(name="Alta", value="alta"),
    ])
    async def priority(self, interaction: discord.Interaction, livello: app_commands.Choice[str]):
        if not await self._get_staff_ticket(interaction):
            return
        await self.bot.db.set_ticket_priority(interaction.channel_id, livello.value)
        await interaction.response.send_message(
            f"Priorità impostata su **{livello.name}**.", ephemeral=True
        )

    async def _get_staff_ticket(self, interaction):
        if not await self._staff_ticket(interaction):
            return None
        ticket = await self.bot.db.get_ticket(interaction.channel_id)
        if not ticket or ticket["status"] != "open":
            await interaction.response.send_message(
                "Usa questo comando dentro un ticket aperto.", ephemeral=True
            )
            return None
        return ticket

    async def _staff_ticket(self, interaction):
        if interaction.guild_id != SERVER_MAIN_ID or not await is_staff(interaction):
            await interaction.response.send_message(
                "Questo comando è riservato allo staff dei ticket nel server principale.",
                ephemeral=True,
            )
            return False
        return True


class TicketPanelCommand(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="pannello_ticket", description="Invia il pannello per aprire un ticket")
    async def panel(self, interaction: discord.Interaction,
                    canale: discord.TextChannel | None = None):
        if interaction.guild_id != SERVER_MAIN_ID or not await is_staff(interaction):
            return await interaction.response.send_message(
                "Solo lo staff può pubblicare il pannello nel server principale.",
                ephemeral=True,
            )
        target = canale or interaction.channel
        if not isinstance(target, discord.TextChannel):
            return await interaction.response.send_message(
                "Scegli un canale testuale del server principale.", ephemeral=True
            )
        if target.guild.id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "Il pannello può essere pubblicato solo nel server principale.", ephemeral=True
            )
        panel_embed = discord.Embed(
            title="🎫 Assistenza N&O S.R.L.",
            description=(
                "Scegli una categoria qui sotto per aprire un ticket: richiesta bonus, "
                "contestazione della direzione, segnalazione, contatto con i Partner o altro. "
                "Ti verranno richieste le informazioni necessarie per aiutarti."
            ),
            color=0x176B55,
        )
        if interaction.guild.icon:
            panel_embed.set_thumbnail(url=interaction.guild.icon.url)
        try:
            await target.send(embed=panel_embed, view=TicketPanel())
        except discord.Forbidden:
            return await interaction.response.send_message(
                "Non ho i permessi per inviare il pannello in quel canale.", ephemeral=True
            )
        await interaction.response.send_message(
            f"Pannello ticket pubblicato in {target.mention}.", ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(Ticket(bot))
    await bot.add_cog(TicketPanelCommand(bot))
