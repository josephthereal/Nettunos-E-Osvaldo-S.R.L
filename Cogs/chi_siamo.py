import discord
from discord import app_commands
from discord.ext import commands

from Config import SERVER_MAIN_ID


class ChiSiamo(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(
        name="chi_siamo",
        description="Pubblica la presentazione della N&O S.R.L.",
    )
    @app_commands.guild_only()
    @app_commands.describe(channel="Canale di destinazione; se vuoto usa il canale del comando")
    async def chi_siamo(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
    ):
        if interaction.guild_id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "Questo comando è disponibile solo nel server principale N&O S.R.L.",
                ephemeral=True,
            )

        destination = channel or interaction.channel
        if not isinstance(destination, discord.abc.Messageable) or not hasattr(destination, "mention"):
            return await interaction.response.send_message(
                "Non riesco a trovare un canale in cui pubblicare il messaggio.",
                ephemeral=True,
            )
        if getattr(destination, "guild", None) is None or destination.guild.id != SERVER_MAIN_ID:
            return await interaction.response.send_message(
                "Scegli un canale del server principale N&O S.R.L.", ephemeral=True
            )

        description = (
            "Tutto è nato da una semplice chiacchierata tra due grandi amici, "
            "**Nettunos** e **Osvaldo**, uniti dalla stessa visione e dalla voglia "
            "di costruire qualcosa di importante in città.\n\n"
            "Il primo passo è stato l'acquisizione dello *Sport Race*, rilevato e "
            "completamente rinnovato fino a diventare l'attuale **Emerals Underground**. "
            "Da quel primo successo, la loro intesa li ha spinti a espandersi, fondando "
            "la **N&O S.R.L.**: la società madre di cui sono **Managing Partner** e "
            "attraverso la quale dirigono oggi **6 attività fondamentali**:\n\n"
            "> 🏁 **Emerals Underground** *(ex Sport Race)* — Il punto di partenza del "
            "gruppo, dedicato ai motori e all'intrattenimento.\n"
            "> 🏨 **Mirror Hotel & Restaurant** *(ex Asgard)* — Ospitalità di livello e "
            "alta cucina in un'unica location.\n"
            "> 🦪 **Pearls** — Eleganza, stile e ristorazione esclusiva.\n"
            "> 🏍️ **Concessionario Moto** — Il punto di riferimento per gli amanti "
            "delle due ruote.\n"
            "> 📺 **Weazel News** — Informazione, media e voce diretta su tutto ciò "
            "che accade in città.\n"
            "> 🪝 **Rimozione Forzata** — Efficienza, sicurezza stradale e supporto "
            "operativo costante.\n\n"
            "Dietro **N&O S.R.L.** non c'è solo business, ma un legame di fiducia "
            "solido tra due amici e l'obiettivo di garantire qualità e professionalità "
            "in ogni settore.\n\n"
            "👑 **Managing Partner:** Nettunos & Osvaldo\n"
            "🤵 **Soci Nominativi:** Joseph & Isac"
        )
        embed = discord.Embed(
            title="🏢 CHI SIAMO | N&O S.R.L.",
            description=description,
            color=0x176B55,
        )
        try:
            await destination.send(embed=embed)
        except discord.Forbidden:
            return await interaction.response.send_message(
                "Non ho i permessi per inviare messaggi e embed in quel canale.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            print(f"Errore pubblicazione /chi_siamo: {error}")
            return await interaction.response.send_message(
                "Discord non è riuscito a pubblicare l'embed. Riprova tra poco.",
                ephemeral=True,
            )

        await interaction.response.send_message(
            f"Presentazione pubblicata in {destination.mention}.", ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(ChiSiamo(bot))
