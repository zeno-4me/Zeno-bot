"""الفاصل: صورة تنرسل بعد الرسائل في رومات تحددها الإدارة (من /dashboard ← الفاصل)."""
import asyncio
import base64
import hashlib
import io
import time

import discord
from discord.ext import commands

from database import db

DELAY = 2.0   # ثواني ننتظرها بعد آخر رسالة، عشان رشقة رسائل تاخذ فاصل واحد بدل ما نغرق الروم


class Separator(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.pending = {}   # channel_id -> مهمة الإرسال المؤجلة
        self.last = {}      # channel_id -> آخر رسالة فاصل (لحذفها لو الخيار مفعل)
        self.cache = {}     # guild_id -> (بصمة, bytes)
        self.warned = set()
        self.urls = {}      # guild_id -> (رابط، وقت الجلب) لملفات الرفع الكبيرة

    def cog_unload(self):
        for task in self.pending.values():
            task.cancel()

    async def payload(self, guild: discord.Guild):
        """يرجع (file|None, نص|None): إما ملف نرفعه، أو رابط ينرسل ويتحول لإيمبود."""
        rec = await db.kv_get(guild.id, "separator_img", default=None)
        if not rec:
            return None, None
        kind = rec.get("type", "bytes")
        if kind == "link":
            return None, rec["url"]
        if kind == "msg":
            # روابط ديسكورد تنتهي صلاحيتها، فنجيب رابط جديد من رسالة التخزين ونحتفظ فيه 6 ساعات
            hit = self.urls.get(guild.id)
            if not hit or time.time() - hit[1] > 6 * 3600:
                channel = guild.get_channel(rec["channel"])
                message = await channel.fetch_message(rec["message"])
                hit = (message.attachments[0].url, time.time())
                self.urls[guild.id] = hit
            return None, hit[0]
        key = hashlib.md5(rec["data"].encode()).hexdigest()
        cached = self.cache.get(guild.id)
        if not cached or cached[0] != key:
            cached = (key, base64.b64decode(rec["data"]))
            self.cache[guild.id] = cached
        return discord.File(io.BytesIO(cached[1]), filename=rec["name"]), None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if (message.author.bot or not message.guild or message.webhook_id
                or message.type not in (discord.MessageType.default, discord.MessageType.reply)):
            return
        cfg = await db.kv_get(message.guild.id, "separator", default={})
        if not cfg.get("enabled") or message.channel.id not in cfg.get("channels", []):
            return
        old = self.pending.pop(message.channel.id, None)
        if old:
            old.cancel()
        self.pending[message.channel.id] = asyncio.create_task(self.send_later(message.channel))

    async def send_later(self, channel):
        try:
            await asyncio.sleep(DELAY)
            cfg = await db.kv_get(channel.guild.id, "separator", default={})
            file, text = await self.payload(channel.guild)
            if not cfg.get("enabled") or not (file or text):
                return
            if cfg.get("delete_previous") and channel.id in self.last:
                try:
                    await channel.get_partial_message(self.last[channel.id]).delete()
                except discord.HTTPException:
                    pass
            sent = await channel.send(text, file=file) if file else await channel.send(text)
            self.last[channel.id] = sent.id
        except asyncio.CancelledError:
            raise
        except (discord.HTTPException, IndexError, AttributeError) as e:
            self.urls.pop(channel.guild.id, None)
            if channel.id not in self.warned:   # نبلغ مرة وحدة بس
                self.warned.add(channel.id)
                print(f"⚠️ الفاصل: ما قدرت أرسل في {channel.id}: {e}")
        finally:
            if self.pending.get(channel.id) is asyncio.current_task():
                self.pending.pop(channel.id, None)


async def setup(bot):
    await bot.add_cog(Separator(bot))
