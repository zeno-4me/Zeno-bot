"""وضع الغياب: /afk سبب  أو  AFK سبب."""
import time
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from database import db, reply

NOTIFY_GAP = 60      # نفس العضو في نفس الروم: تنبيه واحد كل دقيقة
NONE = discord.AllowedMentions.none()


def parse(content: str) -> Optional[str]:
    """سبب الغياب لو الرسالة أمر AFK، وإلا None."""
    parts = (content or "").strip().split(None, 1)
    if not parts or parts[0].lower() != "afk":
        return None
    return parts[1].strip() if len(parts) > 1 else "بدون سبب"


class AFK(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.cache = {}
        self.sent = {}

    async def get(self, gid, uid):
        if (gid, uid) not in self.cache:
            self.cache[(gid, uid)] = await db.kv_get(gid, "afk", uid)
        return self.cache[(gid, uid)]

    async def set(self, gid, uid, reason):
        data = {"reason": reason[:300], "since": time.time()}
        self.cache[(gid, uid)] = data
        await db.kv_set(gid, "afk", uid, data)
        for k in [k for k in self.sent if k[1] == uid]:
            del self.sent[k]

    @app_commands.command(name="afk", description="تفعيل وضع الغياب")
    @app_commands.guild_only()
    async def afk(self, interaction: discord.Interaction, reason: str = "بدون سبب"):
        await self.set(interaction.guild_id, interaction.user.id, reason)
        await reply(interaction, f"💤 {interaction.user.mention} صار AFK:\n`{reason[:300]}`", allowed_mentions=NONE)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or message.webhook_id:
            return
        gid, uid = message.guild.id, message.author.id
        reason = parse(message.content)
        if reason is not None:
            await self.set(gid, uid, reason)
            return await message.reply(f"💤 صرت AFK:\n`{reason[:300]}`", mention_author=False, allowed_mentions=NONE)
        if await self.get(gid, uid):
            self.cache[(gid, uid)] = None
            await db.kv_del(gid, "afk", uid)
            await message.channel.send(f"👋 أهلاً برجوعك {message.author.mention}، شلت وضع AFK.",
                                       delete_after=10, allowed_mentions=NONE)
        for member in message.mentions[:5]:   # تشمل الرد على رسالته مع المنشن
            await self._notify(message, member)
        ref = message.reference and message.reference.resolved
        if isinstance(ref, discord.Message) and ref.author not in message.mentions:
            await self._notify(message, ref.author)

    async def _notify(self, message, member):
        if member.bot or member.id == message.author.id:
            return
        data = await self.get(message.guild.id, member.id)
        key = (message.channel.id, member.id)
        if not data or time.time() - self.sent.get(key, 0) < NOTIFY_GAP:
            return
        self.sent[key] = time.time()
        await message.channel.send(f"{member.mention} في حالة AFK :\n\n`{data['reason']}`", allowed_mentions=NONE)


async def setup(bot):
    await bot.add_cog(AFK(bot))
