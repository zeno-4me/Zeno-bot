"""البوشنات: تطلع من البكجات وتفعّلها من /inventory ← البوشنات، وتأثيرها على السيرفر كله.
  ✨ ×2 خبرة • 💰 ×2 كريدت (الأرباح) • 🍀 ×2 فرصة ألقاب جديدة من البكجات.
  استخدام أكثر من بوشن = يزيد الوقت، ما يزيد المضاعف (٣ بوشنات ×2 لـ5د = ×2 لـ15د)."""
import random
import time

import discord
from discord.ext import commands

from database import db, reply, edit_reply

KINDS = {   # المفتاح: (إيموجي، الاسم، وصف التأثير)
    "xp": ("✨", "بوشن الخبرة", "×2 خبرة (كتابي وصوتي وجوائز الإنجازات)"),
    "credits": ("💰", "بوشن الكريدت", "×2 كريدت من الأرباح (يومي، ألعاب، إنجازات)"),
    "luck": ("🍀", "بوشن الحظ", "×2 فرصة ألقاب جديدة من البكجات"),
}
# مدة البوشن حسب البكج + فرصة نزوله لكل بكج يتفتح
PACK_POTION = {"bronze": dict(secs=300, chance=0.08), "silver": dict(secs=900, chance=0.15), "gold": dict(secs=1800, chance=0.25)}
MAX_STACK = 12 * 3600      # أقصى وقت متراكم للبوشن الواحد


def dur_text(secs: int) -> str:
    h, rem = divmod(int(secs), 3600)
    m, s = divmod(rem, 60)
    parts = ([f"{h} ساعة"] if h else []) + ([f"{m} دقيقة"] if m else []) + ([f"{s} ثانية"] if s and not h else [])
    return " و ".join(parts) or "0"


class Potions(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        db._boosts = {}
        try:
            for gid, _, data in await db.kv_items("boost"):
                db._boosts[gid] = data
        except Exception as e:
            print(f"⚠️ تحميل البوشنات المفعّلة: {e}")

    # ───────── المخزون والتفعيل ─────────
    async def inventory(self, gid: int, uid: int) -> dict:
        return await db.kv_get(gid, "potion_inv", uid, default={})

    async def give(self, gid: int, uid: int, kind: str, secs: int, n: int = 1):
        inv = await self.inventory(gid, uid)
        key = f"{kind}:{secs}"
        inv[key] = inv.get(key, 0) + n
        await db.kv_set(gid, "potion_inv", uid, inv)

    async def roll_drops(self, gid: int, uid: int, pack_key: str, qty: int) -> list:
        """يرجع [(نوع، ثواني، عدد)] اللي نزلت من فتح qty بكج."""
        spec = PACK_POTION.get(pack_key)
        if not spec:
            return []
        got = {}
        for _ in range(qty):
            if random.random() < spec["chance"]:
                kind = random.choice(list(KINDS))
                got[kind] = got.get(kind, 0) + 1
        for kind, n in got.items():
            await self.give(gid, uid, kind, spec["secs"], n)
        return [(k, spec["secs"], n) for k, n in got.items()]

    async def active(self, gid: int) -> dict:
        return {k: v for k, v in (await db.kv_get(gid, "boost", default={})).items() if v > time.time()}

    async def use(self, gid: int, uid: int, kind: str, secs: int, n: int):
        """يستهلك n بوشن ويمدد الوقت. يرجع (تم، رسالة، وقت الانتهاء)."""
        inv = await self.inventory(gid, uid)
        key = f"{kind}:{secs}"
        have = inv.get(key, 0)
        n = min(n, have)
        if n <= 0:
            return False, "❌ ما عندك من هذا البوشن.", 0
        boost = await db.kv_get(gid, "boost", default={})
        now = time.time()
        end = max(now, boost.get(kind, 0))
        room = int(now + MAX_STACK - end)
        fit = room // secs
        if fit <= 0:
            return False, f"❌ الوقت المتراكم وصل الحد ({dur_text(MAX_STACK)}). انتظر لين ينقص.", end
        n = min(n, fit)
        inv[key] = have - n
        if inv[key] <= 0:
            inv.pop(key)
        end += n * secs
        boost[kind] = end
        await db.kv_set(gid, "potion_inv", uid, inv)
        await db.kv_set(gid, "boost", "", boost)
        db._boosts[gid] = boost
        return True, f"{n}", end


def panel_embed(guild, inv: dict, active: dict, note: str = None) -> discord.Embed:
    e = discord.Embed(title="🧪 البوشنات", color=discord.Color.from_rgb(155, 89, 182))
    lines = [note + "\n"] if note else []
    lines.append("**⏳ المفعّل الحين على السيرفر كله:**")
    if active:
        for k, end in active.items():
            lines.append(f"{KINDS[k][0]} {KINDS[k][1]} — ينتهي <t:{int(end)}:R>")
    else:
        lines.append("ما فيه بوشن شغال.")
    lines.append("\n**🎒 بوشناتك:**")
    if inv:
        for key, n in sorted(inv.items()):
            kind, secs = key.split(":")
            lines.append(f"{KINDS[kind][0]} {KINDS[kind][1]} • {dur_text(int(secs))} — **×{n}**")
    else:
        lines.append("ما عندك بوشنات. تطلع من البكجات: **/store** ← البكجات 🎁")
    lines.append("\n💡 استخدام أكثر من بوشن **يزيد الوقت** مو المضاعف: ٣ بوشنات ×2 لـ5 دقايق = ×2 لـ15 دقيقة.")
    e.description = "\n".join(lines)
    return e


class UseModal(discord.ui.Modal):
    def __init__(self, view, key, have):
        kind, secs = key.split(":")
        super().__init__(title=f"{KINDS[kind][1]} — {dur_text(int(secs))}"[:45])
        self.view_, self.key = view, key
        self.n = discord.ui.TextInput(label=f"كم بوشن تبي تستخدم؟ (عندك {have})", default="1", max_length=4)
        self.add_item(self.n)

    async def on_submit(self, i: discord.Interaction):
        raw = self.n.value.strip()
        if not raw.isdigit() or int(raw) < 1:
            return await reply(i, "❌ اكتب رقم صحيح.", ephemeral=True)
        kind, secs = self.key.split(":")
        cog = i.client.get_cog("Potions")
        ok, msg, end = await cog.use(i.guild_id, i.user.id, kind, int(secs), int(raw))
        if not ok:
            return await reply(i, msg, ephemeral=True)
        try:   # إعلان للجميع لأن التأثير على السيرفر كله
            await i.channel.send(f"🧪 {i.user.mention} فعّل **{KINDS[kind][1]}** ({msg}× {dur_text(int(secs))}) — "
                                 f"{KINDS[kind][2]} لكل السيرفر لين <t:{int(end)}:t> (<t:{int(end)}:R>)!",
                                 allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            pass
        await self.view_.refresh(i, f"✅ فعّلت {msg} بوشن.")


class PotionView(discord.ui.View):
    def __init__(self, cog, user, inv, back=None):
        super().__init__(timeout=300)
        self.cog, self.user, self.back = cog, user, back
        self.inv = inv
        self.build()

    def build(self):
        self.clear_items()
        if self.inv:
            sel = discord.ui.Select(placeholder="🧪 اختر بوشن تستخدمه", options=[
                discord.SelectOption(label=f"{KINDS[k.split(':')[0]][1]} • {dur_text(int(k.split(':')[1]))}", value=k,
                                     emoji=KINDS[k.split(":")[0]][0], description=f"عندك ×{n}")
                for k, n in sorted(self.inv.items())][:25])

            async def picked(i: discord.Interaction):
                await i.response.send_modal(UseModal(self, sel.values[0], self.inv.get(sel.values[0], 0)))

            sel.callback = picked
            self.add_item(sel)
        if self.back:
            b = discord.ui.Button(label="رجوع", emoji="⬅️", row=1)
            b.callback = self.back
            self.add_item(b)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user.id:
            await reply(interaction, "❌ هذي اللوحة مو لك. اكتب /inventory.", ephemeral=True)
            return False
        return True

    async def refresh(self, i: discord.Interaction, note: str = None):
        self.inv = await self.cog.inventory(i.guild_id, self.user.id)
        self.build()
        emb = panel_embed(i.guild, self.inv, await self.cog.active(i.guild_id), note)
        await edit_reply(i, content=None, embed=emb, view=self)


async def setup(bot):
    await bot.add_cog(Potions(bot))
