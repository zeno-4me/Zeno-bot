"""
بكجات الألقاب: تفتحها بنقاط اللعب (Z.points) وتطلع لك ألقاب ألعاب بندرات مختلفة.
- /store ← البكجات: لوحة فيها 3 بكجات (50 / 250 / 500 نقطة) وتقدر تفتح أي عدد دفعة وحدة.
- اللقب المكرر يتحول تلقائياً إلى كريدت حسب الندرة.
- الألقاب تنحفظ في الحقيبة وتجهّزها من /inventory ← الألقاب.
"""
import traceback

import discord
from discord import app_commands
from discord.ext import commands

from database import db, reply

try:
    from cogs import pack_titles as pt
except ImportError:
    import pack_titles as pt

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
COLOR = 0x9B59B6
MAX_DESC = 3800


def _fmt_odds(pack: dict) -> str:
    parts = []
    for r in pt.RARITY_ORDER:
        if r in pack["odds"]:
            parts.append(f"{pt.RARITY[r][1]} {pt.RARITY[r][0]} {pack['odds'][r]:g}%")
    return " • ".join(parts)


def main_embed(points: int, note: str = "") -> discord.Embed:
    e = discord.Embed(title="🎁 بكجات الألقاب", color=COLOR)
    lines = [f"⭐ نقاط اللعب عندك: **{points:,}**\n"
             f"تفتح البكج بنقاط اللعب وتطلع لك **ألقاب ألعاب** (من {len(pt.TITLES)} لقب). تقدر تفتح أي عدد دفعة وحدة.\n"]
    for key, p in pt.PACKS.items():
        lines.append(f"{p['emoji']} **{p['name']}** — **{p['price']:,}** نقطة\n└ أعلى ندرة: {pt.RARITY[p['max_rarity']][1]} {pt.RARITY[p['max_rarity']][0]}\n└ {_fmt_odds(p)}")
    lines.append("\n♻️ **اللقب المكرر** يتحول كريدت: " + " • ".join(
        f"{pt.RARITY[r][1]} {pt.RARITY[r][2]:,}$" for r in pt.RARITY_ORDER))
    lines.append("🎒 جهّز ألقابك من **/inventory** ← تحرير بطاقاتي ← تحرير البروفايل.")
    lines.append("🧪 كل بكج فيه فرصة ينزل لك **بوشن** (خبرة / كريدت / حظ ×2 للسيرفر كله): "
                 "🥉 8% لـ5 دقايق • 🥈 15% لـ15 دقيقة • 🥇 25% لـ30 دقيقة.")
    e.description = "\n".join(lines)
    if note:
        e.set_footer(text=note)
    return e


def result_embed(pack: dict, qty: int, res: dict, member: discord.abc.User) -> discord.Embed:
    new_t = [pt.TITLE_BY_N[int(k.split(":", 1)[1])] for k in res["new"]]
    dup_t = [(pt.TITLE_BY_N[int(k.split(":", 1)[1])], rf) for k, rf in res["dups"]]
    top = max([t["rarity"] for t in new_t] + [t["rarity"] for t, _ in dup_t], key=pt.RARITY_ORDER.index)
    e = discord.Embed(title=f"{pack['emoji']} فتحت {qty:,} × {pack['name']}", color=discord.Color.from_rgb(*{
        "common": (149, 165, 166), "rare": (52, 152, 219), "epic": (155, 89, 182),
        "legendary": (230, 126, 34), "mythic": (231, 76, 60)}[top]))
    lines = [f"⭐ المدفوع: **{qty * pack['price']:,}** نقطة • المتبقي: **{res['points_left']:,}**",
             f"🆕 ألقاب جديدة: **{len(new_t)}** • ♻️ مكررة: **{len(dup_t)}**"]

    # ملخص حسب الندرة
    cnt_new, cnt_dup = {}, {}
    for t in new_t:
        cnt_new[t["rarity"]] = cnt_new.get(t["rarity"], 0) + 1
    for t, _ in dup_t:
        cnt_dup[t["rarity"]] = cnt_dup.get(t["rarity"], 0) + 1
    if qty > 1:
        lines.append("\n**📊 النتيجة حسب الندرة:**")
        for r in reversed(pt.RARITY_ORDER):
            a, b = cnt_new.get(r, 0), cnt_dup.get(r, 0)
            if a or b:
                lines.append(f"{pt.RARITY[r][1]} {pt.RARITY[r][0]}: {a + b:,}  (جديد {a:,} • مكرر {b:,})")

    # الألقاب الجديدة (الأندر أول)
    if new_t:
        lines.append("\n**🆕 الألقاب الجديدة:**")
        shown, used = 0, sum(len(x) + 1 for x in lines)
        for t in sorted(new_t, key=lambda t: (-pt.RARITY_ORDER.index(t["rarity"]), t["n"])):
            ln = f"{pt.RARITY[t['rarity']][1]} {t['name']}"
            if used + len(ln) + 40 > MAX_DESC:
                lines.append(f"… و **{len(new_t) - shown:,}** لقب جديد ثاني (شوفهم في /inventory)")
                break
            lines.append(ln)
            used += len(ln) + 1
            shown += 1
    if dup_t:
        lines.append(f"\n♻️ المكرر تحوّل إلى **${res['credits_gain']:,}** كريدت" +
                     (f" (رصيدك الحين ${res['credits']:,})" if res.get("credits") is not None else ""))
    e.description = "\n".join(lines)
    e.set_footer(text="🎒 جهّز ألقابك من /inventory ← الألقاب")
    return e


class QtyModal(discord.ui.Modal):
    def __init__(self, pack_key: str, view: "PacksView"):
        p = pt.PACKS[pack_key]
        super().__init__(title=f"{p['name']} — {p['price']:,} نقطة للبكج")
        self.pack_key, self.pv = pack_key, view
        self.qty = discord.ui.TextInput(label=f"كم بكج تبي تفتح؟ (1 - {pt.MAX_PACKS_PER_BUY:,})", default="1",
                                        min_length=1, max_length=5, required=True)
        self.add_item(self.qty)

    async def on_submit(self, interaction: discord.Interaction):
        raw = str(self.qty.value).translate(_AR_DIGITS).replace(",", "").replace("،", "").strip()
        if not raw.isdigit() or not (1 <= int(raw) <= pt.MAX_PACKS_PER_BUY):
            return await reply(interaction, f"❌ اكتب رقم من 1 إلى {pt.MAX_PACKS_PER_BUY:,}.", ephemeral=True)
        qty = int(raw)
        pack = pt.PACKS[self.pack_key]
        cost = qty * pack["price"]
        gid, uid = interaction.guild_id, interaction.user.id
        await interaction.response.defer()
        try:
            points = await db.get_game_points(gid, uid)
            if points < cost:
                return await interaction.followup.send(
                    f"❌ نقاطك ما تكفي: تحتاج **{cost:,}** نقطة وعندك **{points:,}**. "
                    f"أقصى عدد تقدر تفتحه: **{points // pack['price']:,}**.", ephemeral=True)
            pulls = []
            lucky = db.boost_mult(gid, "luck") > 1
            owned = set(await db.get_user_items(gid, uid)) if lucky else set()
            for _ in range(qty):
                t = pt.roll_lucky(self.pack_key, owned) if lucky else pt.roll(self.pack_key)
                owned.add(pt.item_key(t["n"]))
                pulls.append((pt.item_key(t["n"]), pt.refund(t)))
            res = await db.open_title_packs(gid, uid, cost, pulls)
            if res.get("status") != "ok":
                return await interaction.followup.send("❌ نقاطك ما تكفي (تغيّر رصيدك قبل ثواني). جرّب مرة ثانية.", ephemeral=True)
            emb = result_embed(pack, qty, res, interaction.user)
            if lucky:
                emb.description += "\n🍀 **بوشن الحظ شغال:** ضاعفت فرصة الألقاب الجديدة!"
            potions = interaction.client.get_cog("Potions")
            drops = await potions.roll_drops(gid, uid, self.pack_key, qty) if potions else []
            if drops:
                from cogs.potions import KINDS, dur_text
                emb.description += "\n\n🧪 **نزلت لك بوشنات:**\n" + "\n".join(
                    f"{KINDS[k][0]} {KINDS[k][1]} • {dur_text(s)} ×{n}" for k, s, n in drops) + "\n(فعّلها من /inventory ← البوشنات)"
            if getattr(db, "ach_hook", None):
                await db.ach_hook(gid, uid, "pack_open", qty, interaction.channel)
        except Exception as e:
            traceback.print_exc()
            return await interaction.followup.send(f"❌ صار خطأ أثناء فتح البكجات: `{type(e).__name__}: {str(e)[:150]}`", ephemeral=True)
        try:
            await interaction.edit_original_response(embed=emb, view=self.pv)
        except discord.HTTPException:
            await interaction.followup.send(embed=emb, view=self.pv, ephemeral=True)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        traceback.print_exception(type(error), error, error.__traceback__)
        try:
            await reply(interaction, f"❌ صار خطأ: `{str(error)[:120]}`", ephemeral=True)
        except Exception:
            pass


class PacksView(discord.ui.View):
    def __init__(self, user_id: int):
        super().__init__(timeout=600)
        self.user_id = user_id
        for key, p in pt.PACKS.items():
            b = discord.ui.Button(label=f"{p['name']} • {p['price']:,}", emoji=p["emoji"], style=discord.ButtonStyle.primary)
            b.callback = self._buy_cb(key)
            self.add_item(b)
        home = discord.ui.Button(label="الرئيسية", emoji="🏠", style=discord.ButtonStyle.secondary, row=1)
        home.callback = self._home
        self.add_item(home)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await reply(interaction, "❌ هذي اللوحة مو لك. اكتب /store ← البكجات.", ephemeral=True)
            return False
        return True

    def _buy_cb(self, key):
        async def cb(interaction: discord.Interaction):
            try:
                await interaction.response.send_modal(QtyModal(key, self))
            except Exception as e:
                traceback.print_exc()
                await reply(interaction, f"❌ تعذر فتح نافذة العدد: `{type(e).__name__}: {str(e)[:120]}`", ephemeral=True)
        return cb

    async def _home(self, interaction: discord.Interaction):
        await interaction.response.defer()
        points = await db.get_game_points(interaction.guild_id, interaction.user.id)
        try:
            await interaction.edit_original_response(embed=main_embed(points), view=self)
        except discord.HTTPException:
            await interaction.followup.send(embed=main_embed(points), view=self, ephemeral=True)

    async def on_error(self, interaction, error, item):
        traceback.print_exception(type(error), error, error.__traceback__)


class Packs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def open_packs(self, interaction: discord.Interaction):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            points = await db.get_game_points(interaction.guild_id, interaction.user.id)
            await interaction.followup.send(embed=main_embed(points), view=PacksView(interaction.user.id), ephemeral=True)
        except Exception as e:
            traceback.print_exc()
            await interaction.followup.send(f"❌ تعذر فتح البكجات: `{type(e).__name__}: {str(e)[:150]}`", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Packs(bot))
