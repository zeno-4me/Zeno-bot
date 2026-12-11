"""
قسم 🎉 الأحداث في /dashboard (للإدارة فقط):
- كل حدث له زر تفعيل/إيقاف. أول ما ينفعّل الحدث، أطقمه تنضاف للأعضاء في /store ← تبويب «الأطقم الخاصة».
- لما ينوقف الحدث يختفي التبويب (أو الطقم) عن الأعضاء، واللي اشتراه يبقى عنده ويجهّزه من /inventory.
- كل حدث له سعر مخصص لطقمه (افتراضيه من profile_art.py).
"""
import discord

from database import db, reply

try:
    from cogs.dash_common import NavView, ModalBase, show
    from cogs import profile_art as pa
except ImportError:
    from dash_common import NavView, ModalBase, show
    import profile_art as pa


def event_price(st: dict, cfg: dict) -> int:
    """سعر طقم حدث: السعر المخصص من اللوحة وإلا سعر الطقم الافتراضي."""
    custom = (cfg.get("prices") or {}).get(st.get("event") or "")
    try:
        custom = int(custom or 0)
    except (TypeError, ValueError):
        custom = 0
    return custom if custom > 0 else pa.set_price(st)


class PriceModal(ModalBase, title="سعر طقم الحدث"):
    def __init__(self, back, ev: dict, current: int):
        super().__init__()
        self.back, self.ev = back, ev
        self.price_in = discord.ui.TextInput(label=f"سعر طقم «{ev['name']}» بالكريدت", default=str(current),
                                             max_length=9, required=True)
        self.add_item(self.price_in)

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.price_in.value.strip().replace(",", "").replace("،", "")
        if not raw.isdigit() or int(raw) <= 0:
            return await reply(interaction, "❌ اكتب سعر رقم صحيح أكبر من صفر (مثل 4500).", ephemeral=True)
        cfg = await db.get_events_cfg(interaction.guild_id)
        cfg["prices"][self.ev["key"]] = int(raw)
        await db.set_events_cfg(interaction.guild_id, cfg)
        await show_events(interaction, self.back)


async def open_events(interaction: discord.Interaction, back):
    await show_events(interaction, back)


async def show_events(interaction: discord.Interaction, back):
    cfg = await db.get_events_cfg(interaction.guild_id)
    active = set(cfg["active"])
    lines = []
    for ev in pa.EVENTS.values():
        sets = pa.EVENT_SETS.get(ev["key"], [])
        price = event_price(sets[0], cfg) if sets else 0
        lines.append(f"{ev['emoji']} **{ev['name']}** — {'🟢 مفعّل' if ev['key'] in active else '🔴 متوقف'}\n"
                     f"└ {ev['desc']}\n└ 💳 السعر: **${price:,}**")
    emb = discord.Embed(
        title="🎉 الأحداث", color=discord.Color.red(),
        description=("فعّل الحدث وأطقمه تظهر للأعضاء في **/store** ← **الأطقم الخاصة**، وأوقفه وتختفي عنهم.\n"
                     "اللي اشترى الطقم يبقى عنده ويجهّزه من **/inventory**.\n\n" + "\n\n".join(lines)))

    view = NavView()
    for i, ev in enumerate(pa.EVENTS.values()):
        on = ev["key"] in active

        def make_toggle(ev=ev, on=on):
            async def cb(i_: discord.Interaction):
                c = await db.get_events_cfg(i_.guild_id)
                act = [k for k in c["active"] if k != ev["key"]]
                if not on:
                    act.append(ev["key"])
                c["active"] = act
                await db.set_events_cfg(i_.guild_id, c)
                await show_events(i_, back)
            return cb

        def make_price(ev=ev):
            async def cb(i_: discord.Interaction):
                c = await db.get_events_cfg(i_.guild_id)
                sets = pa.EVENT_SETS.get(ev["key"], [])
                cur = event_price(sets[0], c) if sets else 0
                await i_.response.send_modal(PriceModal(back, ev, cur))
            return cb

        view.add_btn(f"إيقاف {ev['name']}" if on else f"تفعيل {ev['name']}", make_toggle(),
                     discord.ButtonStyle.danger if on else discord.ButtonStyle.success, row=min(i, 3), emoji=ev["emoji"])
        view.add_btn("السعر", make_price(), discord.ButtonStyle.secondary, row=min(i, 3), emoji="💳")
    view.add_back(back, row=4, label="رجوع للوحة")
    await show(interaction, emb, view)


async def setup(bot):
    """ملف واجهة فقط، لا يضيف أوامر."""
    pass
