import os
import discord
from discord import app_commands
from discord.ext import commands, tasks
from database import db, reply, FLUSH_INTERVAL_MINUTES


def _admin_ids() -> set:
    """آيديات الإدارة العليا من المتغير ZENO_ADMIN_IDS (مفصولة بفاصلة). مالك البوت مسموح له دائماً."""
    raw = os.getenv("ZENO_ADMIN_IDS", "")
    return {int(x) for x in raw.replace(" ", "").split(",") if x.isdigit()}


class DbCache(commands.Cog):
    """يرفع كاش الخبرة والنشاط للداتابيز كل 15 دقيقة، وفيه أمر /flush للإدارة العليا."""

    def __init__(self, bot):
        self.bot = bot
        self.auto_flush.change_interval(minutes=FLUSH_INTERVAL_MINUTES)
        self.auto_flush.start()

    async def cog_unload(self):
        self.auto_flush.cancel()
        try:
            res = await db.flush()
            if res["users"] or res["activity"]:
                print(f"💾 رفع نهائي قبل الإغلاق: {res['users']} عضو، {res['activity']} سجل نشاط")
        except Exception as e:
            print(f"⚠️ فشل الرفع النهائي قبل الإغلاق: {e}")

    @tasks.loop(minutes=15)
    async def auto_flush(self):
        try:
            res = await db.flush()
            if res["users"] or res["activity"]:
                print(f"💾 تم رفع الكاش ({res['db']}): {res['users']} عضو، {res['activity']} سجل نشاط")
        except Exception as e:
            print(f"⚠️ فشل رفع الكاش، البيانات محفوظة بالذاكرة وبتنرفع بالمحاولة الجاية: {e}")
            return
        await self._update_backup()

    async def _update_backup(self):
        """بعد كل رفع: نحدث النسخة الاحتياطية (فقط إذا الأساسية انستخدمت من آخر نسخ)."""
        try:
            await db.connect()
            if db.pool.touched and await db.pool.sync_backup():
                print("🗄️ تم تحديث القاعدة الاحتياطية")
        except Exception as e:
            print(f"⚠️ فشل تحديث الاحتياطية: {type(e).__name__}: {e}")

    @auto_flush.before_loop
    async def _before_auto_flush(self):
        await self.bot.wait_until_ready()

    async def _allowed(self, user: discord.abc.User) -> bool:
        return user.id in _admin_ids() or await self.bot.is_owner(user)

    @app_commands.command(name="flush", description="رفع بيانات الكاش للداتابيز فوراً (للإدارة العليا فقط)")
    async def flush(self, interaction: discord.Interaction):
        if not await self._allowed(interaction.user):
            return await reply(interaction, "❌ هذا الأمر للإدارة العليا فقط.", ephemeral=True)
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        try:
            res = await db.flush()
        except Exception as e:
            return await reply(interaction, f"❌ فشل الرفع، البيانات باقية بالذاكرة ولا تضيع:\n`{e}`", ephemeral=True)
        if not res["users"] and not res["activity"]:
            return await reply(interaction, f"✅ ما فيه شي جديد للرفع (القاعدة {res['db']}).", ephemeral=True)
        await reply(interaction,
                    f"✅ تم الرفع للقاعدة {res['db']}: `{res['users']}` عضو، `{res['activity']}` سجل نشاط.\n"
                    f"تقدر تحدّث البوت الحين.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(DbCache(bot))
