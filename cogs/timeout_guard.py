"""أثناء التايم: حذف رسائل العضو، وفصله من الصوت ومنعه من الرجوع. ينتهي تلقائياً بانتهاء المدة."""
import time

import discord
from discord.ext import commands

import delete_ctx
from database import db


class TimeoutGuard(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def muted(self, member: discord.Member) -> bool:
        if member.is_timed_out():
            return True
        data = await db.kv_get(member.guild.id, "longmute", member.id)   # الكتم الأطول من 28 يوم
        return bool(data and data["until"] > time.time())

    async def _voice_kick(self, member: discord.Member):
        if member.voice and member.voice.channel:
            try:
                await member.move_to(None, reason="العضو عليه تايم")
            except discord.HTTPException as e:
                print(f"⚠️ فصل {member} من الصوت (تأكد من صلاحية Move Members): {e}")

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if after.timed_out_until != before.timed_out_until and after.is_timed_out():
            await self._voice_kick(after)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before, after):
        if after.channel and after.channel != before.channel and await self.muted(member):
            await self._voice_kick(member)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or message.author.bot or not isinstance(message.author, discord.Member):
            return
        if await self.muted(message.author):
            delete_ctx.mark(message.id, "العضو عليه تايم (تلقائي)")
            try:
                await message.delete()
            except discord.HTTPException:
                pass


async def setup(bot):
    await bot.add_cog(TimeoutGuard(bot))
