"""العقوبات التلقائية، الكتم الطويل، حماية السبام والرايد."""
import time
from collections import defaultdict, deque
from datetime import timedelta

import discord
from discord.ext import commands, tasks

import delete_ctx
from database import db
from zutils import format_duration
try:
    from cogs import game_core as gc
except ImportError:
    import game_core as gc

DISCORD_MAX = 28 * 86400   # أقصى تايم أوت يسمح به ديسكورد
ACTIONS_AR = {"timeout": "كتم", "kick": "طرد", "ban": "حظر"}


async def apply_mute(member: discord.Member, seconds: int, reason: str):
    """كتم لأي مدة: اللي أطول من 28 يوم نجدده تلقائياً لين تنتهي."""
    first = min(seconds, DISCORD_MAX)
    await member.timeout(timedelta(seconds=first), reason=reason)
    if seconds > DISCORD_MAX:
        await db.kv_set(member.guild.id, "longmute", member.id,
                        {"until": time.time() + seconds, "next": time.time() + first - 3600})
    else:
        await clear_mute(member.guild.id, member.id)


async def clear_mute(guild_id: int, user_id: int):
    if await db.kv_get(guild_id, "longmute", user_id):
        await db.kv_del(guild_id, "longmute", user_id)


async def punish_for_warnings(member: discord.Member, count: int):
    cfg = await db.kv_get(member.guild.id, "protect", default={})
    if not cfg.get("punish_enabled"):
        return None
    rule = cfg.get("rules", {}).get(str(count))
    if not rule:
        return None
    action, reason = rule["action"], f"عقوبة تلقائية: {count} تحذيرات"
    try:
        if action == "timeout":
            await apply_mute(member, rule["seconds"], reason)
            what = f"كتم لمدة {format_duration(rule['seconds'])}"
        elif action == "kick":
            await member.kick(reason=reason)
            what = "طرد"
        else:
            await member.ban(reason=reason, delete_message_seconds=0)
            what = "حظر"
    except discord.HTTPException:
        return f"⚠️ ما قدرت أطبق العقوبة التلقائية على {member.mention} (تأكد من الصلاحيات وترتيب الرتب)."
    return f"⚖️ {member.mention}: {what} ({reason})"


async def log(guild: discord.Guild, text: str):
    st = await db.get_guild_settings(guild.id)
    ch = guild.get_channel(st.get("log_channel_id") or 0)
    if ch:
        try:
            await ch.send(embed=discord.Embed(title="🚨 الحماية", description=text, color=discord.Color.orange()),
                          allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            pass


class Protection(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.msgs = defaultdict(deque)    # (guild, user) -> رسائل حديثة
        self.joins = defaultdict(deque)   # guild -> أوقات الدخول
        self.raid_until = {}
        self._cleaned = False
        self.mute_loop.start()

    def cog_unload(self):
        self.mute_loop.cancel()

    @commands.Cog.listener()
    async def on_ready(self):
        # لو البوت أعاد التشغيل وسط لعبة: نشيل صلاحيات الثريد المؤقتة
        if self._cleaned:
            return
        self._cleaned = True
        for gid, key, _ in await db.kv_items("threadperm"):
            guild = self.bot.get_guild(gid)
            if guild:
                await gc.restore_thread_talk(guild, int(key))

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
            return
        st = await db.get_guild_settings(message.guild.id)
        if not st.get("anti_spam") or message.author.guild_permissions.manage_messages:
            return
        cfg = await db.kv_get(message.guild.id, "protect", default={})
        limit, window = cfg.get("spam_count", 6), cfg.get("spam_seconds", 8)
        now = time.time()
        q = self.msgs[(message.guild.id, message.author.id)]
        q.append((now, message))
        while q and now - q[0][0] > window:
            q.popleft()
        mentions = len(message.raw_mentions) + len(message.raw_role_mentions)
        mass = mentions > cfg.get("max_mentions", 6)
        if len(q) < limit and not mass:
            return
        batch = [m for _, m in q] if len(q) >= limit else [message]
        q.clear()
        try:
            for m in batch[-100:]:
                delete_ctx.mark(m.id, "حماية السبام (تلقائي)")
            await message.channel.delete_messages(batch[-100:])
        except discord.HTTPException:
            pass
        seconds = cfg.get("spam_mute", 300)
        try:
            await apply_mute(message.author, seconds, "حماية السبام")
            note = f"🚫 {message.author.mention} انكتم {format_duration(seconds)} بسبب {'المنشن الجماعي' if mass else 'السبام'}."
        except discord.HTTPException:
            note = f"🚫 {message.author.mention} يسوي سبام وما قدرت أكتمه."
        await message.channel.send(note, delete_after=15)
        await log(message.guild, note)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild
        muted = await db.kv_get(guild.id, "longmute", member.id)
        if muted and muted["until"] > time.time():   # طلع ورجع عشان يهرب من الكتم
            try:
                await apply_mute(member, int(muted["until"] - time.time()), "استكمال كتم سابق")
            except discord.HTTPException:
                pass
        cfg = await db.kv_get(guild.id, "protect", default={})
        if not cfg.get("raid_enabled"):
            return
        now = time.time()
        q = self.joins[guild.id]
        q.append((now, member))
        while q and now - q[0][0] > cfg.get("raid_seconds", 20):
            q.popleft()
        targets = [member]
        if len(q) >= cfg.get("raid_joins", 8) and now > self.raid_until.get(guild.id, 0):
            self.raid_until[guild.id] = now + 600
            targets = [m for _, m in q]
            await log(guild, f"**اشتباه رايد:** {len(q)} دخلوا خلال {cfg.get('raid_seconds', 20)} ثانية.")
        if now > self.raid_until.get(guild.id, 0):
            return
        days = cfg.get("raid_min_age", 7)
        for m in targets:   # وقت الرايد: نطرد الحسابات الجديدة بس
            if days and (discord.utils.utcnow() - m.created_at).days < days:
                try:
                    await m.kick(reason="حماية الرايد: حساب جديد")
                    await log(guild, f"تم طرد {m.mention} (حساب جديد وقت رايد).")
                except discord.HTTPException:
                    pass

    @tasks.loop(minutes=5)
    async def mute_loop(self):
        now = time.time()
        for gid, uid, data in await db.kv_items("longmute"):
            if now >= data["until"]:
                await db.kv_del(gid, "longmute", uid)
                continue
            if now < data["next"]:
                continue
            guild = self.bot.get_guild(gid)
            member = guild.get_member(int(uid)) if guild else None
            if not member:
                continue
            left = data["until"] - now
            first = min(left, DISCORD_MAX)
            try:
                await member.timeout(timedelta(seconds=first), reason="تجديد كتم طويل")
            except discord.HTTPException:
                continue
            data["next"] = now + first - 3600 if left > DISCORD_MAX else data["until"]
            await db.kv_set(gid, "longmute", uid, data)

    @mute_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Protection(bot))
