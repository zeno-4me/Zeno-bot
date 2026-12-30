"""حفظ مرفقات الرسائل قبل الحذف + إشعار الأونر بالخاص عند أي حذف."""
import asyncio
import collections
import io
import time
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import delete_ctx
from database import db

MAX_FILE = 8 * 1024 * 1024       # أكبر ملف نحفظه
MAX_TOTAL = 60 * 1024 * 1024     # سقف الذاكرة لكل المرفقات


class DeleteNotify(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.files = collections.OrderedDict()   # message_id -> task ترجع [(name, bytes)]
        self.sizes = {}
        self.queue = asyncio.Queue(maxsize=500)
        self.worker = None
        self._enabled = {}
        self._category = {}

    async def cog_load(self):
        self.worker = asyncio.create_task(self._run())

    async def cog_unload(self):
        if self.worker:
            self.worker.cancel()

    async def enabled(self, gid: int) -> bool:
        if gid not in self._enabled:
            self._enabled[gid] = bool(await db.kv_get(gid, "dmdelete", default=True))
        return self._enabled[gid]

    async def watched(self, guild, channel_id: int) -> bool:
        """الإشعارات مفعّلة وهذا الروم داخل كاتاجوري السجلات المحدد."""
        if not await self.enabled(guild.id):
            return False
        if guild.id not in self._category:
            self._category[guild.id] = await db.kv_get(guild.id, "dmdelete_cat", default=None)
        channel = guild.get_channel_or_thread(channel_id)
        cat = self._category[guild.id]
        return bool(cat and channel and channel.category_id == cat)

    # ───── المرفقات ─────
    async def _download(self, message: discord.Message):
        out = []
        for a in message.attachments:
            if a.size > MAX_FILE:
                continue
            try:
                out.append((a.filename, await a.read()))
            except discord.HTTPException:
                pass
        self.sizes[message.id] = sum(len(d) for _, d in out)
        while sum(self.sizes.values()) > MAX_TOTAL and self.files:
            old, _ = self.files.popitem(last=False)
            self.sizes.pop(old, None)
        return out

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild and message.attachments and not message.author.bot:
            self.files[message.id] = asyncio.ensure_future(self._download(message))

    async def files_for(self, message_id: int) -> list:
        task = self.files.get(message_id)
        return await task if task else []

    # ───── الإشعارات ─────
    async def _run(self):
        while True:
            guild_id, emb, files = await self.queue.get()
            try:
                guild = self.bot.get_guild(guild_id)
                owner = guild and (guild.owner or await self.bot.fetch_user(guild.owner_id))
                if owner:
                    await owner.send(embed=emb)
                    for name, data in files:
                        await owner.send(file=discord.File(io.BytesIO(data), filename=name))
            except discord.HTTPException as e:
                print(f"⚠️ إشعار الحذف للأونر: {e}")
            await asyncio.sleep(1.2)   # نتجنب حظر Discord

    def _push(self, gid, emb, files=()):
        try:
            self.queue.put_nowait((gid, emb, files))
        except asyncio.QueueFull:
            print("⚠️ طابور إشعارات الحذف ممتلئ")

    async def _describe(self, guild, channel_id, message_id, entry):
        note = delete_ctx.lookup(message_id, channel_id)
        if entry is None:
            if not guild.me.guild_permissions.view_audit_log:
                return "غير معروف (البوت ما عنده صلاحية سجل التدقيق)", "غير معروفة"
            return "الأرجح صاحب الرسالة (استنتاج، Discord ما سجّل منفّذ)", "حذف ذاتي غالباً"
        uid = entry.user.id if entry.user else entry.user_id
        user = entry.user or self.bot.get_user(uid)
        if uid == self.bot.user.id:
            return f"🤖 البوت (<@{uid}>)", note or "إجراء من البوت"
        if user and user.bot:
            return f"🤖 البوت **{user}** (<@{uid}>)", "حذف بواسطة بوت (Discord ما يوضح مين استخدم أمره)"
        return f"<@{uid}>", "حذف يدوي من عضو"

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        guild = payload.guild_id and self.bot.get_guild(payload.guild_id)
        if not guild or not await self.watched(guild, payload.channel_id):
            return
        msg = payload.cached_message
        audit = self.bot.get_cog("AuditLog")
        entry = await audit.delete_entry(guild, payload.channel_id, payload.message_id,
                                         msg.author.id if msg else None) if audit else None
        if msg is not None and msg.author.bot and entry is None and guild.me.guild_permissions.view_audit_log:
            return   # البوتات تحذف رسائلها المؤقتة بنفسها، ما نزعج الأونر
        who, how = await self._describe(guild, payload.channel_id, payload.message_id, entry)
        e = discord.Embed(title="🗑️ حذف رسالة", color=0xE74C3C, timestamp=discord.utils.utcnow())
        e.add_field(name="الكاتب", value=msg.author.mention if msg else "غير معروف (الرسالة غير محفوظة)")
        e.add_field(name="الروم", value=f"<#{payload.channel_id}>")
        e.add_field(name="وقت الحذف", value=f"<t:{int(time.time())}:F>")
        e.add_field(name="حذفها", value=who, inline=False)
        e.add_field(name="الطريقة", value=how, inline=False)
        e.add_field(name="المحتوى", value=(msg.content[:1000] if msg and msg.content else "—"), inline=False)
        if msg and msg.attachments:
            e.add_field(name="المرفقات", value="\n".join(a.filename for a in msg.attachments)[:1000], inline=False)
        e.set_footer(text=f"{guild.name} • ID: {payload.message_id}")
        self._push(guild.id, e, await self.files_for(payload.message_id))
        for old in (msg.embeds if msg else [])[:3]:   # نرسل السجل المحذوف نفسه
            self._push(guild.id, old)

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent):
        guild = payload.guild_id and self.bot.get_guild(payload.guild_id)
        if not guild or not await self.watched(guild, payload.channel_id):
            return
        audit = self.bot.get_cog("AuditLog")
        entry = await audit.actor(guild, discord.AuditLogAction.message_bulk_delete, payload.channel_id) if audit else None
        note = delete_ctx.lookup(0, payload.channel_id)
        who, how = await self._describe(guild, payload.channel_id, 0, entry)
        if entry is None:
            who, how = "غير معروف", note or "حذف جماعي"
        msgs = sorted(payload.cached_messages, key=lambda m: m.id)
        text = "\n\n".join(f"[{m.created_at:%Y-%m-%d %H:%M}] {m.author}: {m.content}"
                           + "".join(f" [{a.filename}]" for a in m.attachments) for m in msgs)
        e = discord.Embed(title=f"🧹 حذف جماعي: {len(payload.message_ids)} رسالة", color=0xE74C3C,
                          description=f"**الروم:** <#{payload.channel_id}>\n**الوقت:** <t:{int(time.time())}:F>\n"
                                      f"**المنفّذ:** {who}\n**الطريقة:** {how}")
        files = [("deleted_messages.txt", text.encode("utf-8"))] if text else []
        for m in msgs:
            if len(files) >= 10:
                break
            files += await self.files_for(m.id)
        self._push(guild.id, e, files[:10])

    @app_commands.command(name="dmdelete", description="إشعارات حذف رومات السجلات بالخاص (للأونر فقط)")
    @app_commands.guild_only()
    async def dmdelete(self, interaction: discord.Interaction, enabled: bool,
                       category: Optional[discord.CategoryChannel] = None):
        if interaction.user.id != interaction.guild.owner_id:
            return await interaction.response.send_message("❌ للأونر فقط.", ephemeral=True)
        gid = interaction.guild_id
        await db.kv_set(gid, "dmdelete", "", enabled)
        self._enabled[gid] = enabled
        if category:
            await db.kv_set(gid, "dmdelete_cat", "", category.id)
            self._category[gid] = category.id
        cat = await db.kv_get(gid, "dmdelete_cat", default=None)
        if not enabled:
            text = "⏸️ موقفة."
        elif cat:
            text = f"✅ مفعّلة لرومات كاتاجوري <#{cat}>."
        else:
            text = "⚠️ حدد كاتاجوري السجلات: `/dmdelete enabled:True category:...`"
        await interaction.response.send_message(text, ephemeral=True)


async def setup(bot):
    await bot.add_cog(DeleteNotify(bot))
