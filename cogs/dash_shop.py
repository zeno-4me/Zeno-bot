"""
قسم المتجر في /dashboard: تحديد الرتبة اللي ينشئ البوت العائلات والرتب الخاصة والكلانات تحتها.
"""
import discord

from database import db, reply

try:
    from cogs.dash_common import NavView, show
except ImportError:
    from dash_common import NavView, show


async def open_shop(interaction: discord.Interaction, back):
    await show_shop(interaction, back)


async def show_shop(interaction: discord.Interaction, back):
    guild = interaction.guild
    cfg = await db.get_shop_cfg(guild.id)
    anchor = guild.get_role(cfg["anchor_role_id"]) if cfg["anchor_role_id"] else None
    me_top = guild.me.top_role

    if anchor is None:
        status = f"⚠️ ما تم تحديد رتبة — البوت ينشئ الرتبة ثم يرفعها تحت رتبته ({me_top.mention}) مباشرة، يعني فوق أغلب الرتب. حدد رتبة مرجع لو تبيها تحت رتبة معينة."
    elif anchor.position >= me_top.position:
        status = f"❌ {anchor.mention} فوق رتبة البوت ({me_top.mention}) أو بنفس مستواها. ارفع رتبة البوت فوقها."
    else:
        status = f"✅ الرتب الجديدة تنشأ مباشرة تحت {anchor.mention}."

    emb = discord.Embed(
        title="🛒 إعدادات المتجر", color=discord.Color.gold(),
        description=("حدد **رتبة المرجع**: كل رتبة خاصة أو عائلة أو كلان يشتريها الأعضاء ينشئها البوت "
                     "تحت هذي الرتبة مباشرة.\n\n"
                     f"**الحالة:** {status}\n\n"
                     "📌 رتبة البوت لازم تكون **فوق** رتبة المرجع، وللبوت صلاحية *إدارة الرتب*."))

    view = NavView()

    sel = discord.ui.RoleSelect(placeholder="🎚️ اختر رتبة المرجع...", min_values=1, max_values=1, row=0)

    async def on_pick(i: discord.Interaction):
        role = sel.values[0]
        if role.is_default() or role.managed:
            return await reply(i, "❌ اختر رتبة عادية (مو @everyone ولا رتبة بوت/تكامل).", ephemeral=True)
        if role.position >= i.guild.me.top_role.position:
            return await reply(i, "❌ هذي الرتبة فوق رتبة البوت أو بنفس مستواها، اختر رتبة أقل أو ارفع رتبة البوت.",
                               ephemeral=True)
        await db.set_shop_cfg(i.guild_id, {"anchor_role_id": role.id})
        await show_shop(i, back)

    sel.callback = on_pick
    view.add_item(sel)

    async def clear(i: discord.Interaction):
        await db.set_shop_cfg(i.guild_id, {"anchor_role_id": 0})
        await show_shop(i, back)

    view.add_btn("إلغاء التحديد", clear, discord.ButtonStyle.danger, row=1, emoji="🗑️", disabled=anchor is None)
    view.add_back(back, row=1, label="رجوع للوحة")
    await show(interaction, emb, view)


async def setup(bot):
    """ملف واجهة فقط، لا يضيف أوامر."""
    pass
