import discord
from discord.ext import commands
import aiohttp
import asyncio
import io
from urllib.parse import urlparse

# مواقع تعطي الملف مباشرة حتى لو ديسكورد ما طلّع Embed (أضف غيرها هنا)
DIRECT_HOSTS = {"d.xeezz.com", "d.fxtwitter.com", "d.fixupx.com", "d.vxtwitter.com"}


class EmbedToFile(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # الحالة الافتراضية: مطفي لين تكتب zc.file أول مرة
        self.enabled = False

    @commands.command(name="file")
    @commands.is_owner()
    async def toggle_file_converter(self, ctx, state: str = None):
        """تفعيل أو إيقاف تحويل روابط الـ Embed إلى ملفات (للأونر فقط)."""
        if state is None:
            # يبدّل الحالة: لو مطفي يشتغل، ولو شغال يطفي
            self.enabled = not self.enabled
        elif state.lower() == "off":
            self.enabled = False
        elif state.lower() == "on":
            self.enabled = True
        else:
            await ctx.send("استخدم: `zc.file` أو `zc.file on` أو `zc.file off`.")
            return

        try:
            await ctx.message.add_reaction("✔️" if self.enabled else "❌")
        except discord.HTTPException as e:
            print(f"[EmbedToFile] فشل إضافة التفاعل: {e}")

        status = "مفعّل" if self.enabled else "مطفي"
        await ctx.send(f"تم تغيير حالة تحويل الروابط إلى ملفات: **{status}**.")

    @toggle_file_converter.error
    async def file_error(self, ctx, error):
        if isinstance(error, commands.NotOwner):
            await ctx.send("هذا الأمر للأونر فقط.")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not self.enabled:
            return
        if message.author.bot or not message.guild:
            return
        if "http" not in message.content:
            return
        # تجاهل لو الرسالة هي نفسها أمر البوت
        if message.content.startswith("zc."):
            return

        # روابط المواقع المباشرة نحملها بدون انتظار الـ Embed
        candidates = [
            word for word in message.content.split()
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
                if message.embeds:
                    break
            else:
                return

            # كل الروابط المرشحة بالترتيب: فيديو ثم صورة ثم صورة مصغرة
            candidates = []
            for embed in message.embeds:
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
        content = message.content.strip()
        if len(content.split()) == 1 and content.startswith("http") and not message.attachments:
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
