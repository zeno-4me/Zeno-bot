"""تحرير بطاقة الرانك (من /inventory ← تحرير بطاقاتي ← تحرير الرانك): ثيم، خلفية، لون، وشعارات الإنجازات."""
import io
import traceback

import discord
from discord.ext import commands

from database import db, reply

import achievements_data as AD
try:
    from cogs import decor, rank_art as ra
except ImportError:
    import decor
    import rank_art as ra

PAGE = 25
MAX_BADGES = 5
ACCENTS = {"ذهبي": (255, 196, 61), "وردي": (255, 120, 170), "بنفسجي": (167, 107, 255), "أزرق": (80, 160, 255),
           "تركوازي": (60, 220, 200), "أخضر": (90, 220, 120), "أحمر": (255, 90, 100), "برتقالي": (255, 150, 60),
           "أبيض": (240, 240, 250)}
TABS = (("theme", "الثيم", "🎨"), ("bg", "الخلفية", "🌄"), ("accent", "اللون", "🖌️"), ("badges", "الشعارات", "🏅"))
TIER_EMOJI = {"easy": "🟤", "medium": "⚪", "hard": "🟡", "extreme": "🔴", "secret": "🟣"}


class RankEditView(discord.ui.View):
    def __init__(self, cog, user, cfg, items, completed):
        super().__init__(timeout=600)
        self.cog, self.user, self.items, self.completed = cog, user, items, completed
        self.draft = {k: v for k, v in cfg.items() if v}
        self.draft["badges"] = [b for b in self.draft.get("badges", []) if b in completed]
        self.tab, self.page, self.pages = "theme", 0, 1
        self.build()

    async def interaction_check(self, interaction):
        if interaction.user.id != self.user.id:
            await reply(interaction, "❌ هذي اللوحة مو لك. اكتب /inventory.", ephemeral=True)
            return False
        return True

    async def on_error(self, interaction, error, item):
        traceback.print_exception(type(error), error, error.__traceback__)
        try:
            await reply(interaction, f"❌ صار خطأ: `{str(error)[:120]}`", ephemeral=True)
        except Exception:
            pass

    def options(self):
        d = self.draft
        if self.tab == "theme":
            cur = d.get("theme") or ra.DEFAULT_THEME
            return [discord.SelectOption(label=t["name"], value=k, default=(k == cur)) for k, t in ra.THEMES.items()]
        if self.tab == "bg":
            cur = d.get("bg", "")
            out = [discord.SelectOption(label="نفس خلفية البروفايل", value="none", default=(cur == ""))]
            for k in sorted(x for x in self.items if x.startswith(("bg:", "set:"))):
                out.append(discord.SelectOption(label=decor.bg_label(k)[:100], value=k, default=(cur == k)))
            return out
        if self.tab == "accent":
            cur = tuple(d["accent"]) if d.get("accent") else None
            out = [discord.SelectOption(label="لون السيرفر الافتراضي", value="none", default=(cur is None))]
            for n, c in ACCENTS.items():
                out.append(discord.SelectOption(label=n, value=",".join(map(str, c)), default=(cur == c)))
            return out
        weight = {"easy": 1, "medium": 2, "hard": 3, "extreme": 4, "secret": 5}
        ids = sorted(self.completed, key=lambda i: (-weight[AD.BY_ID[i]["tier"]], AD.BY_ID[i]["idx"]))
        return [discord.SelectOption(label=AD.BY_ID[i]["name"][:100], value=i, emoji=TIER_EMOJI[AD.BY_ID[i]["tier"]],
                                     description=AD.TIERS[AD.BY_ID[i]["tier"]]["ar"], default=(i in d["badges"])) for i in ids]

    def build(self):
        self.clear_items()
        for key, label, emoji in TABS:
            b = discord.ui.Button(label=label, emoji=emoji, row=0,
                                  style=discord.ButtonStyle.primary if key == self.tab else discord.ButtonStyle.secondary)
            b.callback = self._tab(key)
            self.add_item(b)
        opts = self.options()
        self.pages = max(1, (len(opts) + PAGE - 1) // PAGE)
        self.page = min(self.page, self.pages - 1)
        chunk = opts[self.page * PAGE:(self.page + 1) * PAGE]
        if self.tab == "badges" and not chunk:
            pass   # ما أكمل إنجازات بعد
        elif chunk:
            multi = self.tab == "badges"
            ph = {"theme": "🎨 اختر ثيم البطاقة", "bg": "🌄 اختر الخلفية", "accent": "🖌️ اختر اللون",
                  "badges": f"🏅 اختر شعاراتك (حتى {MAX_BADGES})"}[self.tab]
            if self.pages > 1:
                ph += f" ({self.page + 1}/{self.pages})"
            sel = discord.ui.Select(placeholder=ph, options=chunk, row=1, min_values=0 if multi else 1,
                                    max_values=min(len(chunk), MAX_BADGES) if multi else 1)
            sel.callback = self._picked(sel, [o.value for o in chunk])
            self.add_item(sel)
        if self.pages > 1:
            for label, d, off in (("◀", -1, self.page == 0), ("▶", 1, self.page >= self.pages - 1)):
                b = discord.ui.Button(label=label, row=2, disabled=off)
                b.callback = self._page(d)
                self.add_item(b)
        save = discord.ui.Button(label="حفظ", emoji="✅", row=3, style=discord.ButtonStyle.success)
        save.callback = self.on_save
        reset = discord.ui.Button(label="إعادة ضبط", emoji="♻️", row=3, style=discord.ButtonStyle.secondary)
        reset.callback = self.on_reset
        close = discord.ui.Button(label="إغلاق", emoji="✖️", row=3, style=discord.ButtonStyle.danger)
        close.callback = self.on_close
        for b in (save, reset, close):
            self.add_item(b)

    def _tab(self, key):
        async def cb(i):
            self.tab, self.page = key, 0
            await i.response.defer()
            await self.refresh(i)
        return cb

    def _page(self, d):
        async def cb(i):
            self.page += d
            await i.response.defer()
            await self.refresh(i)
        return cb

    def _picked(self, sel, page_ids):
        async def cb(i):
            note = None
            v = sel.values
            if self.tab == "theme":
                self.draft["theme"] = v[0]
            elif self.tab == "bg":
                self.draft["bg"] = "" if v[0] == "none" else v[0]
            elif self.tab == "accent":
                self.draft["accent"] = None if v[0] == "none" else [int(x) for x in v[0].split(",")]
            else:
                kept = [b for b in self.draft["badges"] if b not in page_ids]
                merged = kept + list(v)
                if len(merged) > MAX_BADGES:
                    note = f"⚠️ الحد الأقصى {MAX_BADGES} شعارات."
                self.draft["badges"] = merged[:MAX_BADGES]
            await i.response.defer()
            await self.refresh(i, note)
        return cb

    async def compose(self, note=None):
        png = await self.cog.ach().build_card(self.user.guild, self.user, self.draft)
        emb = discord.Embed(title="🎨 تحرير بطاقة الرانك", color=discord.Color.blurple(), description=(
            (note + "\n\n" if note else "") + "غيّر الثيم والخلفية واللون والشعارات، ثم اضغط **حفظ**.\n"
            f"🏅 الشعارات المختارة: **{len(self.draft['badges'])}/{MAX_BADGES}**" +
            ("" if self.completed else "\n(ما أكملت إنجازات بعد، تظهر شعاراتك هنا لما تكملها)")))
        emb.set_image(url="attachment://rank.png")
        return emb, discord.File(io.BytesIO(png), filename="rank.png")

    async def refresh(self, i, note=None):
        self.build()
        emb, file = await self.compose(note)
        await i.edit_original_response(embed=emb, attachments=[file], view=self)

    async def on_save(self, i):
        await i.response.defer()
        await db.kv_set(i.guild_id, "rank_cfg", i.user.id, self.draft)
        await self.refresh(i, "✅ انحفظت بطاقتك! تطلع بهذا الشكل في /rank")

    async def on_reset(self, i):
        await i.response.defer()
        self.draft = {"badges": []}
        await self.refresh(i, "♻️ رجعت الإعدادات الافتراضية (اضغط حفظ لتثبيتها).")

    async def on_close(self, i):
        await i.response.defer()
        try:
            await i.delete_original_response()
        except Exception:
            pass
        self.stop()


class RankEdit(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def ach(self):
        return self.bot.get_cog("Achievements")

    async def open(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await reply(interaction, "❌ داخل السيرفر فقط.", ephemeral=True)
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        member = interaction.guild.get_member(interaction.user.id) or interaction.user
        ach = self.ach()
        await ach.load(interaction.guild_id, member.id)
        done = ach.done[(interaction.guild_id, member.id)]
        completed = [i for i, (st, _) in done.items() if st == 2 and i in AD.BY_ID]
        cfg = await ach.rank_cfg(interaction.guild_id, member.id)
        items = await db.get_user_items(interaction.guild_id, member.id)
        view = RankEditView(self, member, cfg, items, completed)
        emb, file = await view.compose()
        await interaction.followup.send(embed=emb, file=file, view=view, ephemeral=True)


async def setup(bot):
    await bot.add_cog(RankEdit(bot))
