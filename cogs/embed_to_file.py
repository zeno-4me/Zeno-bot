import discord
from discord.ext import commands
import aiohttp
import asyncio
import io
from urllib.parse import urlparse

from cogs.linkfix import match_platform

# مواقع تعطي الملف مباشرة حتى لو ديسكورد ما طلّع Embed (أضف غيرها هنا)
DIRECT_HOSTS = {"d.xeezz.com", "d.fxtwitter.com", "d.fixupx.com", "d.vxtwitter.com"}


class EmbedToFile(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # الحالة الافتراضية: مطفي لين تكتب zc.file أول مرة
        self.enabled = False

    async def toggle(self, message: discord.Message, args: list):
        """zc.file / zc.file on / zc.file off (للمالك فقط)."""
        if not args:
            self.enabled = not self.enabled
        elif args[0] in ("on", "off"):
            self.enabled = args[0] == "on"
        else:
            await message.channel.send("استخدم: `zc.file` أو `zc.file on` أو `zc.file off`.")
            return

        try:
            await message.add_reaction("✔️" if self.enabled else "❌")
        except discord.HTTPException as e:
            print(f"[EmbedToFile] فشل إضافة التفاعل: {e}")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        # أمر التشغيل ينقرأ من الرسالة مباشرة مثل باقي أوامر zc. في البوت
        parts = message.content.lower().split()
        if parts and parts[0] == "zc.file":
            if await self.bot.is_owner(message.author):
                await self.toggle(message, parts[1:])
            return

        if not self.enabled:
            return

        # الرسالة المحولة (Forward) نصها فاضي، والرابط يكون داخل message_snapshots
        snapshots = getattr(message, "message_snapshots", [])
        text = " ".join([message.content] + [snap.content for snap in snapshots]).strip()
        if "http" not in text:
            return
        # تجاهل لو الرسالة هي نفسها أمر البوت
        if message.content.startswith("zc."):
            return

        # روابط السوشل ميديا يتكفل فيها linkfix، نتركها عشان ما يتكرر الإرسال
        # (linkfix ما يقرأ الرسائل المحولة، فهذي نتكفل فيها هنا)
        if not snapshots and any(match_platform(word) for word in text.split()):
            return

        # روابط المواقع المباشرة نحملها بدون انتظار الـ Embed
        candidates = [
            word for word in text.split()
            if word.startswith(("http://", "https://"))
            and urlparse(word).hostname in DIRECT_HOSTS
        ]

        if not candidates:
            # ننتظر ديسكورد يولّد الـ Embed (نحاول عدة مرات لأنه أحياناً يتأخر)
            for _ in range(5):
                await asyncio.sleep(1)
                try:
                    message = await message.channel.fetch_message(message.id)
                except discord.HTTPException as e:
                    print(f"[EmbedToFile] تعذر جلب الرسالة: {e}")
                    return
                embeds = list(message.embeds)
                for snap in getattr(message, "message_snapshots", []):
                    embeds.extend(snap.embeds)
                if embeds:
                    break
            else:
                return

            # كل الروابط المرشحة بالترتيب: فيديو ثم صورة ثم صورة مصغرة
            candidates = []
            for embed in embeds:
                for media in (embed.video, embed.image, embed.thumbnail):
                    for url in (media.url, media.proxy_url):
                        if url:
                            candidates.append(url)

            if not candidates:
                return

        raw_data, extension = await self.download(candidates, message.guild.filesize_limit)
        if raw_data is None:
            return

        file = discord.File(io.BytesIO(raw_data), filename=f"file.{extension}")
        try:
            await message.channel.send(
                content=f"بواسطة {message.author.mention}:",
                file=file,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException as e:
            print(f"[EmbedToFile] فشل إرسال الملف: {e}")
            return

        # نحذف الأصلية فقط لو كانت رابط لحاله، عشان ما يضيع كلام العضو
        attachments = list(message.attachments)
        for snap in snapshots:
            attachments.extend(snap.attachments)
        if len(text.split()) == 1 and text.startswith("http") and not attachments:
            try:
                await message.delete()
            except discord.HTTPException as e:
                print(f"[EmbedToFile] فشل حذف الرسالة: {e}")

    async def download(self, urls, max_size):
        """يرجع (البيانات, الامتداد) لأول رابط يعطي صورة أو فيديو فعلاً."""
        types = {
            "image/gif": "gif",
            "image/png": "png",
            "image/jpeg": "jpg",
            "image/webp": "webp",
            "video/mp4": "mp4",
            "video/webm": "webm",
            "video/quicktime": "mov",
        }
        timeout = aiohttp.ClientTimeout(total=30)
        # بعض المواقع ما تعطي الملف إلا لو الطلب من ديسكورد
        headers = {"User-Agent": "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"}
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            for url in urls:
                try:
                    async with session.get(url) as resp:
                        extension = types.get(resp.content_type)
                        if resp.status != 200 or extension is None:
                            print(f"[EmbedToFile] رد غير مناسب: {resp.status} {resp.content_type} {url}")
                            continue
                        is_video = resp.content_type.startswith("video/")
                        if (resp.content_length or 0) > max_size:
                            if is_video:
                                # فيديو أكبر من الحد: نترك الرسالة وما نرسل الصورة المصغرة
                                return None, None
                            continue
                        data = bytearray()
                        async for chunk in resp.content.iter_chunked(65536):
                            data.extend(chunk)
                            if len(data) > max_size:
                                break
                        else:
                            return bytes(data), extension
                        if is_video:
                            return None, None
                except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                    print(f"[EmbedToFile] فشل التحميل: {e}")
        return None, None


async def setup(bot):
    await bot.add_cog(EmbedToFile(bot))
