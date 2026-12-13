import itertools

import discord
from discord.ext import commands, tasks

# Discord mostra "Sta guardando" davanti al testo.
STATUS = [
    "L'Underground",
    "La Rimozione",
    "La Weazel News",
    "Il Concessionario Moto",
    "Il Pearls",
    "Il Mirror Hotel & Restourant",
]
CAMBIO_SECONDI = 60


class Status(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._ciclo = itertools.cycle(STATUS)

    async def cog_load(self):
        self.cambia_status.start()

    async def cog_unload(self):
        self.cambia_status.cancel()

    @tasks.loop(seconds=CAMBIO_SECONDI)
    async def cambia_status(self):
        await self.bot.change_presence(
            activity=discord.Activity(type=discord.ActivityType.watching, name=next(self._ciclo))
        )

    @cambia_status.before_loop
    async def prima_del_cambio(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Status(bot))
