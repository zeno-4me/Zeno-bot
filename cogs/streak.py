"""ستريك السيرفر.
أول رسالة = 1. خلال 24 ساعة من آخر احتساب ما ينحسب شي.
من الساعة 24 إلى 48 أول رسالة ترفعه +1. بعد 48 ساعة ينقطع."""
import asyncio
import time
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from database import db, reply

PERIOD = 24 * 3600


def advance(data: Optional[dict], now: float):
    """يرجع البيانات الجديدة، أو None لو ما تغير شي."""
    if not data:
        return {"cur": 1, "best": 1, "ts": now}
    gap = now - data["ts"]
    if gap < PERIOD:
        return None
    cur = data["cur"] + 1 if gap < 2 * PERIOD else 1
    return {"cur": cur, "best": max(data["best"], cur), "ts": now}


def current(data: Optional[dict], now: float) -> int:
    return data["cur"] if data and now - data["ts"] < 2 * PERIOD else 0


class Streak(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.cache = {}
        self.lock = asyncio.Lock()

    async def get(self, gid, uid):
        if (gid, uid) not in self.cache:
            self.cache[(gid, uid)] = await db.kv_get(gid, "streak", uid)
        return self.cache[(gid, uid)]

    def embed(self, member, data):
        now = time.time()
        cur = current(data, now)
        e = discord.Embed(title=f"🔥 ستريك {member.display_name}", color=0xE67E22)
        e.add_field(name="الحالي", value=str(cur))
        e.add_field(name="الأعلى", value=str(data["best"] if data else 0))
        if cur:
            start, end = int(data["ts"] + PERIOD), int(data["ts"] + 2 * PERIOD)
            e.description = f"الزيادة القادمة تبدأ <t:{start}:R> وينقطع <t:{end}:R>"
        return e

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or message.webhook_id:
            return
        gid, uid = message.guild.id, message.author.id
        async with self.lock:
            new = advance(await self.get(gid, uid), time.time())
            if new:
                self.cache[(gid, uid)] = new
                await db.kv_set(gid, "streak", uid, new)
        if message.content.strip().lower() in ("z.streak", "z.ستريك"):
            await message.reply(embed=self.embed(message.author, await self.get(gid, uid)), mention_author=False)

    @app_commands.command(name="streak", description="ستريكك الحالي وأعلى ستريك")
    @app_commands.guild_only()
    async def streak(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        member = member or interaction.user
        await reply(interaction, embed=self.embed(member, await self.get(interaction.guild_id, member.id)))


async def setup(bot):
    await bot.add_cog(Streak(bot))
