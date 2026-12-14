import discord
from discord import app_commands
from discord.ext import commands
from typing import Optional
from database import reply

class Utility(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="user", description="عرض معلومات الحساب وتاريخ انضمامه للديسكورد والسيرفر")
    async def user(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        target = member or interaction.user
        
        created_ts = int(target.created_at.timestamp())
        joined_ts = int(target.joined_at.timestamp()) if target.joined_at else None

        embed = discord.Embed(title=f"👤 معلومات الحساب - {target.display_name}", color=target.color)
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="الاسم الكامل", value=f"`{target}`", inline=True)
        embed.add_field(name="الآيدي (ID)", value=f"`{target.id}`", inline=True)
        embed.add_field(name="تاريخ إنشاء الحساب", value=f"<t:{created_ts}:F> (<t:{created_ts}:R>)", inline=False)
        
        if joined_ts:
            embed.add_field(name="تاريخ الانضمام للسيرفر", value=f"<t:{joined_ts}:F> (<t:{joined_ts}:R>)", inline=False)
        else:
            embed.add_field(name="تاريخ الانضمام للسيرفر", value="غير معروف", inline=False)

        await reply(interaction, embed=embed)

    @app_commands.command(name="avatar", description="إظهار صورة البروفايل لأي شخص")
    async def avatar(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        target = member or interaction.user
        embed = discord.Embed(title=f"🖼️ صورة حساب - {target.display_name}", color=discord.Color.blue())
        embed.set_image(url=target.display_avatar.url)
        await reply(interaction, embed=embed)

    @app_commands.command(name="banner", description="عرض صورة البانر الخلفية للحساب")
    async def banner(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        target = member or interaction.user
        try:
            fetched_user = await self.bot.fetch_user(target.id)
            if not fetched_user.banner:
                await reply(interaction, "❌ هذا الحساب ليس لديه صورة بانر!", ephemeral=True)
                return
            embed = discord.Embed(title=f"🎨 صورة البانر - {target.display_name}", color=discord.Color.purple())
            embed.set_image(url=fetched_user.banner.url)
            await reply(interaction, embed=embed)
        except Exception:
            await reply(interaction, "❌ تعذر جلب بانر هذا المستخدم.", ephemeral=True)

    @app_commands.command(name="ping", description="فحص سرعة استجابة البوت (Latency)")
    async def ping(self, interaction: discord.Interaction):
        latency = round(self.bot.latency * 1000)
        await reply(interaction, f"🏓 Pong! سرعة استجابة البوت: `{latency}ms`")

    @app_commands.command(name="bot", description="عرض معلومات وإحصائيات البوت")
    async def botinfo(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="🤖 معلومات البوت", 
            description="بوت متكامل ومخصص بأسلوب راقي مع لوحة تحكم داخلية كاملة.", 
            color=discord.Color.gold()
        )
        embed.add_field(name="السيرفرات المتصلة", value=f"`{len(self.bot.guilds)}`", inline=True)
        embed.add_field(name="مكتبة التشغيل", value="ما اتوقع انك مهتم", inline=True)
        embed.add_field(name="نظام التلفيل", value="كتابي + صوتي مفعل", inline=True)
        await reply(interaction, embed=embed)

async def setup(bot):
    await bot.add_cog(Utility(bot))
