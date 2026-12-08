"""
قسم 🎨 التزيين في /dashboard: إضافة وتعديل وحذف الألقاب اللي يشتريها الأعضاء من /store.
(الإطارات والخلفيات والأطقم جاهزة داخل البوت، أسعارها ثابتة بملف profile_art.py)
"""
import discord

from database import db, reply

try:
    from cogs.dash_common import NavView, ModalBase, show, short
    from cogs import profile_art as pa
except ImportError:
    from dash_common import NavView, ModalBase, show, short
    import profile_art as pa

PAGE = 25


class TitleModal(ModalBase, title="لقب للمتجر"):
    def __init__(self, back, title_id: int = 0, name: str = "", price: int = 0):
        super().__init__()
        self.back, self.title_id = back, title_id
        self.name_in = discord.ui.TextInput(label="اللقب (حد أقصى 24 حرف)", default=name, max_length=24, required=True)
        self.price_in = discord.ui.TextInput(label="السعر بالكريدت (0 = مجاني)", default=str(price), max_length=9, required=True)
        self.add_item(self.name_in)
        self.add_item(self.price_in)

    async def on_submit(self, interaction: discord.Interaction):
        name = self.name_in.value.strip()
        raw = self.price_in.value.strip().replace(",", "")
        if not name:
            return await reply(interaction, "❌ اكتب اللقب.", ephemeral=True)
        if not raw.isdigit():
            return await reply(interaction, "❌ السعر لازم يكون رقم صحيح (مثل 500).", ephemeral=True)
        price = int(raw)
        if self.title_id:
            await db.update_cosmetic_title(interaction.guild_id, self.title_id, name, price)
        else:
            new_id = await db.add_cosmetic_title(interaction.guild_id, name, price)
            if new_id is None:
                return await reply(interaction, f"❌ وصلت الحد الأقصى ({db.MAX_COSMETIC_TITLES} لقب). احذف ألقاب قديمة أول.", ephemeral=True)
        await show_decor(interaction, self.back)


async def open_decor(interaction: discord.Interaction, back):
    await show_decor(interaction, back)


async def show_decor(interaction: discord.Interaction, back, page: int = 0):
    gid = interaction.guild_id
    titles = await db.list_cosmetic_titles(gid)
    pages = max(1, (len(titles) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    chunk = titles[page * PAGE:(page + 1) * PAGE]

    def _price(t):
        return "مجاني" if not t["price"] else f"${t['price']:,}"
    lines = [f"• **{t['name']}** — {_price(t)}" for t in chunk] or ["_ما فيه ألقاب بعد._"]

    emb = discord.Embed(title="🎨 التزيين", color=discord.Color.gold(),
                        description=("الأعضاء يشترون من **/store** ويجهّزون من **/inventory**.\n\n"
                                     f"**أسعار ثابتة:** إطار {pa.PRICE_FRAME:,}$ • بلون {pa.PRICE_FRAME_COLOR:,}$ • "
                                     f"لون إضافي {pa.PRICE_RECOLOR:,}$ • خلفية {pa.PRICE_BG:,}$ • طقم {pa.PRICE_SET:,}$\n\n"
                                     f"**🏷️ الألقاب ({len(titles)}/{db.MAX_COSMETIC_TITLES})**\n" + "\n".join(lines)))
    view = NavView()

    async def add(i: discord.Interaction):
        await i.response.send_modal(TitleModal(back))
    view.add_btn("إضافة لقب", add, discord.ButtonStyle.success, row=0, emoji="➕")

    if chunk:
        sel = discord.ui.Select(placeholder="✏️ اختر لقب للتعديل أو الحذف...", row=1,
                                options=[discord.SelectOption(label=short(t["name"], 90), value=str(t["id"]),
                                                              description=f"${t['price']:,}") for t in chunk])

        async def pick(i: discord.Interaction):
            await show_title(i, back, int(sel.values[0]))
        sel.callback = pick
        view.add_item(sel)

    if pages > 1:
        async def prev(i):
            await show_decor(i, back, page - 1)

        async def nxt(i):
            await show_decor(i, back, page + 1)
        view.add_btn("", prev, row=2, emoji="◀️", disabled=page == 0)
        view.add_btn("", nxt, row=2, emoji="▶️", disabled=page >= pages - 1)
    view.add_back(back, row=3, label="رجوع للوحة")
    await show(interaction, emb, view)


async def show_title(interaction: discord.Interaction, back, title_id: int):
    t = await db.get_cosmetic_title(interaction.guild_id, title_id)
    if not t:
        return await show_decor(interaction, back)
    emb = discord.Embed(title=f"🏷️ {t['name']}", color=discord.Color.gold(),
                        description=f"السعر: **{'مجاني' if not t['price'] else '$' + format(t['price'], ',')}**")
    view = NavView()

    async def edit(i: discord.Interaction):
        await i.response.send_modal(TitleModal(back, t["id"], t["name"], t["price"]))

    async def delete(i: discord.Interaction):
        await db.delete_cosmetic_title(i.guild_id, t["id"])
        await show_decor(i, back)

    async def go_back(i: discord.Interaction):
        await show_decor(i, back)
    view.add_btn("تعديل", edit, discord.ButtonStyle.primary, row=0, emoji="✏️")
    view.add_btn("حذف (يسحبه من كل من يملكه)", delete, discord.ButtonStyle.danger, row=0, emoji="🗑️")
    view.add_back(go_back, row=1, label="رجوع")
    await show(interaction, emb, view)


async def setup(bot):
    pass
