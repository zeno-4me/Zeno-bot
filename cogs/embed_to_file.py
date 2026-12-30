import discord
from discord.ext import commands
import aiohttp
import asyncio
import io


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

        # انتظار بسيط عشان ديسكورد يولّد الـ Embed من الرابط
        await asyncio.sleep(1.5)
        try:
            message = await message.channel.fetch_message(message.id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return

        if not message.embeds:
            return

        media_url = None
        filename = "file.gif"

        for embed in message.embeds:
            if embed.video and embed.video.url:
                media_url = embed.video.url
                filename = "video.mp4"
                break
            elif embed.image and embed.image.url:
                media_url = embed.image.url
                filename = "image.gif" if ".gif" in media_url.lower() else "image.png"
                break
            elif embed.thumbnail and embed.thumbnail.url:
                media_url = embed.thumbnail.url
                filename = "image.gif" if ".gif" in media_url.lower() else "image.png"
                break

        if not media_url:
            return

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(media_url) as resp:
                    if resp.status != 200:
                        return
                    raw_data = await resp.read()
        except Exception:
            return

        # حماية من تجاوز حد حجم الملفات المرفوعة في ديسكورد
        max_size = message.guild.filesize_limit
        if len(raw_data) > max_size:
            return

        file = discord.File(io.BytesIO(raw_data), filename=filename)
        try:
            await message.channel.send(
                content=f"بواسطة {message.author.mention}:",
                file=file,
            )
            try:
                await message.delete()
            except discord.Forbidden:
                pass
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(EmbedToFile(bot))
