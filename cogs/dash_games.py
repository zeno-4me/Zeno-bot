"""
قسم الألعاب في /dashboard:
  • رومات الألعاب: لو حددت رومات (أو كاتيجوريات) الألعاب تنلعب فيها بس، وغيرها ممنوع. (فاضية = كل الرومات)
  • روم الفعاليات: الفعالية تصير فيه، ولما الإدارة تكتب «تشغيل» داخله يشتغل وضع الفعاليات فوراً (و«إيقاف» تنهيه).
"""
import discord

from database import db, reply

try:
    from cogs.dash_common import NavView, show, show_id_picker, fmt_ids
    from cogs import game_core as gc
except ImportError:
    from dash_common import NavView, show, show_id_picker, fmt_ids
    import game_core as gc


async def open_games(interaction: discord.Interaction, back):
    await show_games(interaction, back)


async def show_games(interaction: discord.Interaction, back):
    guild = interaction.guild
    cfg = await db.get_games_cfg(guild.id)
    chans = cfg["channels"]
    ev_id = cfg["event_channel_id"]
    ev_ch = guild.get_channel(ev_id) if ev_id else None
    ev_on = await gc.is_event(guild.id)

    emb = discord.Embed(title="🎮 إعدادات الألعاب", color=discord.Color.blurple(),
                        description=("حدد وين تنلعب الألعاب، وروم خاص للفعاليات.\n"
                                     "💡 تقدر تختار **كاتيجوري** كاملة وكل رومات داخلها تنحسب."))
    emb.add_field(name="🕹️ رومات الألعاب",
                  value=(fmt_ids(chans, "channel") + "\n⚠️ الألعاب ممنوعة بأي روم ثاني.") if chans
                  else "غير محددة — الألعاب تنلعب بكل الرومات",
                  inline=False)
    emb.add_field(name="🎪 روم الفعاليات",
                  value=(ev_ch.mention if ev_ch else ("⚠️ الروم انحذف، حدد روم جديد." if ev_id else "غير محدد"))
                        + ("\nاكتب **تشغيل** داخله (للإدارة) وتبدأ الفعالية فوراً، و**إيقاف** تنهيها." if ev_ch else
                           "\nبدونه: الفعالية تشتغل بكل السيرفر عبر `Z.event on`."),
                  inline=False)
    emb.add_field(name="🎉 وضع الفعاليات الحين", value="✅ شغال" if ev_on else "❌ مطفي", inline=True)
    emb.set_footer(text="الألعاب: Z.Game • الدخول مجاني وجوائز ×3 وقت الفعالية")

    view = NavView()

    async def pick_channels(i: discord.Interaction):
        async def save(i2: discord.Interaction, ids: list):
            c = await db.get_games_cfg(i2.guild_id)
            c["channels"] = ids
            await db.set_games_cfg(i2.guild_id, c)
            await show_games(i2, back)

        async def go_back(i2: discord.Interaction):
            await show_games(i2, back)
        await show_id_picker(i, "channel", (await db.get_games_cfg(i.guild_id))["channels"], save, go_back,
                             "🕹️ رومات الألعاب",
                             "الألعاب تنلعب بهذي الرومات بس. **اترك الاختيار فاضي** عشان تسمح بكل الرومات.")

    view.add_btn("رومات الألعاب", pick_channels, discord.ButtonStyle.primary, row=0, emoji="🕹️")

    sel = discord.ui.ChannelSelect(placeholder="🎪 اختر روم الفعاليات...", channel_types=[discord.ChannelType.text],
                                   min_values=1, max_values=1, row=1)

    async def on_event_pick(i: discord.Interaction):
        ch = sel.values[0]
        c = await db.get_games_cfg(i.guild_id)
        c["event_channel_id"] = ch.id
        await db.set_games_cfg(i.guild_id, c)
        gc._event_cache.pop(i.guild_id, None)
        await show_games(i, back)

    sel.callback = on_event_pick
    view.add_item(sel)

    async def clear_event(i: discord.Interaction):
        c = await db.get_games_cfg(i.guild_id)
        c["event_channel_id"] = 0
        await db.set_games_cfg(i.guild_id, c)
        gc._event_cache.pop(i.guild_id, None)
        await show_games(i, back)

    async def clear_chans(i: discord.Interaction):
        c = await db.get_games_cfg(i.guild_id)
        c["channels"] = []
        await db.set_games_cfg(i.guild_id, c)
        await show_games(i, back)

    async def toggle(i: discord.Interaction):
        on = not await gc.is_event(i.guild_id)
        await gc.set_event(i.guild_id, on)
        await show_games(i, back)

    view.add_btn("مسح رومات الألعاب", clear_chans, discord.ButtonStyle.danger, row=0, emoji="🧹", disabled=not chans)
    view.add_btn("مسح روم الفعاليات", clear_event, discord.ButtonStyle.danger, row=2, emoji="🗑️", disabled=not ev_id)
    view.add_btn("إيقاف الفعالية" if ev_on else "تشغيل الفعالية", toggle,
                 discord.ButtonStyle.secondary if ev_on else discord.ButtonStyle.success, row=2, emoji="🎉")
    view.add_back(back, row=3, label="رجوع للوحة")
    await show(interaction, emb, view)


async def setup(bot):
    """ملف واجهة فقط، لا يضيف أوامر."""
    pass
