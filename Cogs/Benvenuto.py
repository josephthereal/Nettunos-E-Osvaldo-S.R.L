from pathlib import Path

import discord
from discord.ext import commands

from Config import CANALE_ARRIVEDERCI, CANALE_BENVENUTO, ROLE_INGRESSO, SERVER_MAIN_ID

COLORE_BENVENUTO = 0x176B55
COLORE_ARRIVEDERCI = 0x8B2E3C
LOGO = Path(__file__).resolve().parent.parent / "Web" / "static" / "img" / "logo.webp"


def _logo_file() -> discord.File | None:
    # Il file va ricreato a ogni invio: Discord lo consuma una sola volta.
    if LOGO.is_file():
        return discord.File(LOGO, filename="logo.webp")
    return None


def _base_embed(member: discord.Member, title: str, description: str, color: int) -> discord.Embed:
    embed = discord.Embed(title=title, description=description, color=color)
    embed.set_thumbnail(url=member.display_avatar.replace(size=512).url)
    embed.timestamp = discord.utils.utcnow()
    return embed


class Benvenuto(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def _invia(self, guild: discord.Guild, channel_id: int, **kwargs):
        channel = guild.get_channel(channel_id)
        if channel is None:
            try:
                channel = await guild.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                print(f"Canale {channel_id} non trovato o non accessibile.")
                return
        try:
            await channel.send(**kwargs)
        except (discord.Forbidden, discord.HTTPException) as error:
            print(f"Impossibile inviare il messaggio in {channel_id}: {error}")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.guild.id != SERVER_MAIN_ID or member.bot:
            return

        # Ruolo d'ingresso. Il ruolo del bot deve stare sopra a questo ruolo.
        role = member.guild.get_role(ROLE_INGRESSO)
        if role is not None:
            try:
                await member.add_roles(role, reason="Ruolo automatico d'ingresso N&O S.R.L.")
            except (discord.Forbidden, discord.HTTPException) as error:
                print(f"Impossibile assegnare il ruolo a {member}: {error}")
        else:
            print(f"Ruolo d'ingresso {ROLE_INGRESSO} non trovato.")

        embed = _base_embed(
            member,
            "🏢 Benvenuto in N&O S.R.L.",
            (
                f"Ciao {member.mention}, siamo lieti di averti con noi!\n\n"
                "Sei entrato nel server ufficiale della **N&O S.R.L.**, il gruppo guidato da "
                "**Nettunos** e **Osvaldo**. Qui trovi tutte le nostre attività, "
                "le informazioni e il supporto del team.\n\n"
                "📜 Leggi con attenzione il regolamento\n"
                "🤝 Rispetta lo staff e gli altri membri\n"
                "🎫 Per qualsiasi necessità apri un ticket\n\n"
                "Ti auguriamo una splendida permanenza. ✨"
            ),
            COLORE_BENVENUTO,
        )
        embed.add_field(name="👤 Nuovo membro", value=f"**{member.display_name}**", inline=True)
        embed.add_field(name="👥 Membri totali", value=f"**{member.guild.member_count}**", inline=True)
        embed.add_field(
            name="📅 Account creato",
            value=discord.utils.format_dt(member.created_at, style="D"),
            inline=True,
        )
        logo = _logo_file()
        if logo:
            embed.set_footer(text="N&O S.R.L. • Il vostro benvenuto", icon_url="attachment://logo.webp")
        else:
            embed.set_footer(text="N&O S.R.L. • Il vostro benvenuto")

        kwargs = {"content": member.mention, "embed": embed,
                  "allowed_mentions": discord.AllowedMentions(users=[member])}
        if logo:
            kwargs["file"] = logo
        await self._invia(member.guild, CANALE_BENVENUTO, **kwargs)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if member.guild.id != SERVER_MAIN_ID or member.bot:
            return

        embed = _base_embed(
            member,
            "👋 Arrivederci da N&O S.R.L.",
            (
                f"**{member.display_name}** ha lasciato il server.\n\n"
                "Ti ringraziamo per il tempo trascorso insieme a noi e ti auguriamo "
                "il meglio per il futuro. Le porte della **N&O S.R.L.** resteranno sempre aperte. 🚪"
            ),
            COLORE_ARRIVEDERCI,
        )
        embed.add_field(name="👤 Utente", value=f"**{member}**", inline=True)
        embed.add_field(name="👥 Membri rimasti", value=f"**{member.guild.member_count}**", inline=True)
        if member.joined_at:
            embed.add_field(
                name="📅 Era con noi dal",
                value=discord.utils.format_dt(member.joined_at, style="D"),
                inline=True,
            )
        logo = _logo_file()
        if logo:
            embed.set_footer(text="N&O S.R.L. • Alla prossima", icon_url="attachment://logo.webp")
        else:
            embed.set_footer(text="N&O S.R.L. • Alla prossima")

        kwargs = {"embed": embed}
        if logo:
            kwargs["file"] = logo
        await self._invia(member.guild, CANALE_ARRIVEDERCI, **kwargs)


async def setup(bot):
    await bot.add_cog(Benvenuto(bot))
