import io
import random
import re
import time
import traceback
from typing import Optional
import discord
from discord import app_commands
from discord.ext import commands
from database import db, reply, level_progress, create_progress_bar, parse_hex

try:
    from cogs import decor
except ImportError:
    import decor

MAX_CREDITS = 1_000_000_000_000


async def ach(gid: int, uid: int, key: str, n: int = 1, channel=None):
    """يبلغ نظام الإنجازات (لو شغال)."""
    hook = getattr(db, "ach_hook", None)
    if hook:
        await hook(gid, uid, key, n, channel)


PROFILE_COOLDOWN = 60


class Economy(commands.Cog):
    def __init__(self, bot):
        self._profile_used = {}
        self.bot = bot

    @app_commands.command(name="credits", description="عرض رصيدك أو تحويل كريدت لعضو آخر")
    async def credits(self, interaction: discord.Interaction, member: Optional[discord.Member] = None, amount: Optional[int] = None):
        if member and amount is not None:
            if member.id == interaction.user.id:
                await reply(interaction, "❌ لا يمكنك تحويل الكريدت لنفسك!", ephemeral=True)
                return
            if member.bot:
                await reply(interaction, "❌ لا يمكنك تحويل الكريدت للبوتات!", ephemeral=True)
                return
            if amount <= 0:
                await reply(interaction, "❌ يرجى إدخال مبلغ صحيح للتحويل!", ephemeral=True)
                return

            if amount > 2_000_000_000:
                await reply(interaction, "❌ المبلغ كبير جداً!", ephemeral=True)
                return

            ok, _ = await db.transfer_credits(interaction.guild_id, interaction.user.id, member.id, amount)
            if not ok:
                await reply(interaction, "❌ رصيدك الحالي لا يكفي لإجراء هذا التحويل!", ephemeral=True)
                return

            await reply(interaction, f"💸 قام {interaction.user.mention} بتحويل **${amount:,}** كريدت إلى {member.mention}!")
        else:
            target = member or interaction.user
            data = await db.get_economy_data(interaction.guild_id, target.id)
            user_credits = data['credits'] if data else 0
            await reply(interaction, f"💳 رصيد {target.mention} الحالي هو: **${user_credits:,}** كريدت.")

    @app_commands.command(name="daily", description="استلام المكافأة اليومية المجانية من الكريدت")
    async def daily(self, interaction: discord.Interaction):
        reward = random.randint(100, 250)   # مكافأة عشوائية حسب الحظ
        ok, remaining = await db.claim_daily(interaction.guild_id, interaction.user.id, reward, 86400)
        if not ok:
            hours, remainder = divmod(remaining, 3600)
            minutes, seconds = divmod(remainder, 60)
            kw = await db.auto_kwargs(interaction.guild_id, "daily_wait", user=interaction.user.mention,
                                      name=interaction.user.display_name, server=interaction.guild.name,
                                      time=f"{hours}h {minutes}m {seconds}s")
            await reply(interaction, ephemeral=True, **(kw or {"content": "⏳ ارجع لاحقاً."}))
            return

        await ach(interaction.guild_id, interaction.user.id, "daily_claim", 1, interaction.channel)
        kw = await db.auto_kwargs(interaction.guild_id, "daily_ok", user=interaction.user.mention,
                                  name=interaction.user.display_name, server=interaction.guild.name,
                                  amount=f"{reward:,}")
        await reply(interaction, **(kw or {"content": "✅ تم استلام المكافأة.", "ephemeral": True}))

    @app_commands.command(name="profile", description="بطاقة بروفايلك (صورة): الرصيد، اللقب، السمعة، اللفل والمركز + المتجر والتزيين")
    @app_commands.guild_only()
    async def profile(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        key, now = (interaction.guild_id, interaction.user.id), time.time()
        left = PROFILE_COOLDOWN - (now - self._profile_used.get(key, 0))
        if left > 0:
            return await reply(interaction, f"⏳ انتظر الكولداون يخلص (باقي {int(left) + 1} ثانية).", ephemeral=True)
        self._profile_used[key] = now
        target = member or interaction.user
        if not interaction.response.is_done():
            await interaction.response.defer()
        info = await decor.build_info(interaction.client, interaction.guild, target)
        title = await decor.title_text(interaction.guild_id, info["eq_title"], info["legacy_title"])
        try:
            png = await decor.render_png(info, info["eq_frame"], info["eq_bg"], title)
            view = decor.ProfileView(info, title)
            view.message = await interaction.followup.send(file=discord.File(io.BytesIO(png), filename="profile.png"), view=view, wait=True)
        except Exception:
            traceback.print_exc()      # لو تعذر رسم الصورة (خط/مكتبة) نرجع للبروفايل النصي بدون ما نخسر شي
            await interaction.followup.send(embed=decor.full_embed(info, title))

    @app_commands.command(name="rep", description="إعطاء نقطة سمعة لشخص آخر (تتاح كل 12 ساعة)")
    async def rep(self, interaction: discord.Interaction, member: discord.Member):
        if member.id == interaction.user.id:
            await reply(interaction, "❌ لا يمكنك إعطاء نقطة سمعة لنفسك!", ephemeral=True)
            return
        if member.bot:
            await reply(interaction, "❌ لا يمكنك إعطاء نقاط سمعة للبوتات!", ephemeral=True)
            return

        ok, remaining = await db.claim_rep(interaction.guild_id, interaction.user.id, member.id, 43200)
        if not ok:
            hours, remainder = divmod(remaining, 3600)
            minutes, seconds = divmod(remainder, 60)
            await reply(interaction, 
                f"⏳ يمكنك إعطاء نقطة سمعة مجدداً بعد `{hours}h {minutes}m {seconds}s`.",
                ephemeral=True
            )
            return

        await ach(interaction.guild_id, interaction.user.id, "rep_given", 1, interaction.channel)
        await ach(interaction.guild_id, member.id, "rep_recv", 1, interaction.channel)
        kw = await db.auto_kwargs(interaction.guild_id, "rep_ok", user=interaction.user.mention,
                                  name=interaction.user.display_name, target=member.mention,
                                  target_name=member.display_name, server=interaction.guild.name)
        await reply(interaction, **(kw or {"content": "✅ تم.", "ephemeral": True}))

    # ───────────── الأمر السري للمالك: Zc.Money ─────────────
    # الاستخدام:  Zc.Money @عضو 5000   (يضبط الرصيد على 5000)
    #             Zc.Money @عضو +500   (يضيف 500)
    #             Zc.Money @عضو -500   (يسحب 500)
    # يقبل منشن أو آيدي العضو. لغير المالك: ما يرد أبداً (سري).
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        content = message.content.strip()
        if not content.lower().startswith("zc.money"):
            return
        if not await self.bot.is_owner(message.author):
            return

        rest = content[len("zc.money"):].strip()
        target_id = message.mentions[0].id if message.mentions else None
        if target_id is None:
            m = re.search(r"\b(\d{15,21})\b", rest)
            target_id = int(m.group(1)) if m else None
        rest = re.sub(r"<@!?\d+>|\b\d{15,21}\b", "", rest).strip().replace(",", "").replace("_", "")
        m = re.fullmatch(r"([+-]?)(\d{1,13})", rest)
        usage = "الاستخدام: `Zc.Money @عضو 5000` (ضبط) • `+500` (إضافة) • `-500` (سحب)"
        if target_id is None or not m:
            return await message.reply(usage, mention_author=False, delete_after=15)

        sign, num = m.group(1), int(m.group(2))
        gid = message.guild.id
        before = (await db.get_economy_data(gid, target_id))["credits"]
        if sign == "+":
            new = before + num
        elif sign == "-":
            new = before - num
        else:
            new = num
        new = max(0, min(new, MAX_CREDITS))
        await db.set_credits(gid, target_id, new)
        await message.channel.send(f"✅ <@{target_id}>: **${before:,}** ← **${new:,}**",
                                   allowed_mentions=discord.AllowedMentions.none(), delete_after=12)
        try:
            await message.delete()
        except discord.HTTPException:
            pass

    # ───────────── الأمر السري للمالك: Zc.Set ─────────────
    # الاستخدام:  Zc.Set @عضو first_frost   (يعطي العضو طقم «الصقيع الأول»: إطار + خلفية + لقب)
    #             Zc.Set @عضو                (بدون اسم = طقم الصقيع الأول)
    # يقبل منشن أو آيدي. لغير المالك: ما يرد أبداً.
    @commands.Cog.listener("on_message")
    async def zc_set(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        content = message.content.strip()
        if not content.lower().startswith("zc.set"):
            return
        if not await self.bot.is_owner(message.author):
            return
        try:
            from cogs import profile_art as pa
        except ImportError:
            import profile_art as pa
        rest = content[len("zc.set"):].strip()
        target_id = message.mentions[0].id if message.mentions else None
        if target_id is None:
            m = re.search(r"\b(\d{15,21})\b", rest)
            target_id = int(m.group(1)) if m else None
        key = re.sub(r"<@!?\d+>|\b\d{15,21}\b", "", rest).strip().lower() or "first_frost"
        st = pa.SET_BY_KEY.get(key)
        if target_id is None or not st:
            keys = " • ".join(pa.SET_BY_KEY)
            return await message.reply(f"الاستخدام: `Zc.Set @عضو first_frost`\nالأطقم: {keys}", mention_author=False, delete_after=20)
        gid = message.guild.id
        new = await db.grant_items(gid, target_id, [f"frame:{st['frame']}:set:{key}", f"set:{key}"])
        await message.channel.send(
            f"❄️ <@{target_id}> " + (f"أخذ طقم **{st['name']}** (إطار + خلفية + لقب) — يجهّزه من /inventory." if new
                                   else f"يملك طقم **{st['name']}** من قبل."),
            allowed_mentions=discord.AllowedMentions.none(), delete_after=15)
        try:
            await message.delete()
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(Economy(bot))
