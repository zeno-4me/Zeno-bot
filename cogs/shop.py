"""
متجر السيرفر: رتبة خاصة / عائلة / كلان.

القواعد:
  • كل شخص يملك رتبة خاصة وحدة وعائلة وحدة فقط (والكلان ترقية للعائلة: لازم تشتري العائلة أول).
  • العضو يقدر ينضم لأكثر من عائلة/كلان.
  • /role  : تعديل اسم الرتبة + اختصار + تعيين نائبين (أول تعديل مجاني، بعدها 10k).
  • الاختصار يشتغل بس لأصحاب الرتبة (مالك الرتبة الخاصة / أعضاء العائلة أو الكلان).
  • /invite: المالك أو نوابه يدعون عضو (يقبل أو يرفض). 3 دعوات بأقل من دقيقة = حظر 10 دقائق
    على العائلة/الكلان كلها (المالك + النواب).
  • النائب ما يقدر يرقّي عائلته لكلان إلا إذا تخلى عن النيابة.
  • مكان إنشاء الرتب يحدده الأدمن من /dashboard (قسم المتجر): الرتب الجديدة تنحط تحت الرتبة المحددة.
"""
import time
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from database import db, reply, edit_reply, fmt_vars

PRICES = {"private": 30_000, "family": 150_000, "clan": 500_000}
EDIT_COST = 10_000
MAX_DEPUTIES = 2
KIND_AR = {"private": "رتبة خاصة", "family": "عائلة", "clan": "كلان"}
KIND_EMOJI = {"private": "💎", "family": "🏠", "clan": "⚔️"}

INVITE_LIMIT = 3            # عدد الدعوات
INVITE_WINDOW = 60          # خلال كم ثانية
INVITE_BAN_SECONDS = 600    # مدة الحظر (10 دقائق)
INVITE_EXPIRE = 300         # الدعوة تنتهي بعد 5 دقائق
TRIGGER_COOLDOWN = 5        # ثواني بين كل رد اختصار بنفس القناة

NO_PINGS = discord.AllowedMentions.none()


def slot_of(kind: str) -> str:
    return "private" if kind == "private" else "group"


def money(n: int) -> str:
    return f"${n:,}"


# ═══════════════════════════ الشراء ═══════════════════════════
async def _refund(gid: int, uid: int, amount: int):
    try:
        await db.update_credits(gid, uid, amount)
    except Exception as e:
        print(f"⚠️ فشل استرجاع {amount} للعضو {uid}: {e}")


async def get_anchor(guild: discord.Guild):
    """رتبة المرجع اللي حددها الأدمن (الرتب الجديدة تنحط تحتها). يرجع (role|None, خطأ|None)."""
    cfg = await db.get_shop_cfg(guild.id)
    rid = cfg.get("anchor_role_id") or 0
    role = guild.get_role(rid) if rid else None
    if role and role.position >= guild.me.top_role.position:
        return role, ("❌ الرتبة المحددة لإنشاء الرتب فوق رتبة البوت (أو بنفس مستواها). "
                      "على الإدارة ترفع رتبة البوت أو تغيّر الإعداد من `/dashboard` ← المتجر.")
    return role, None


async def do_purchase(interaction: discord.Interaction, kind: str) -> str:
    """ينفذ الشراء ويرجع نص النتيجة."""
    guild, member = interaction.guild, interaction.user
    gid, uid = guild.id, member.id
    price = PRICES[kind]
    anchor = None
    group = None

    if kind != "clan":
        if not guild.me.guild_permissions.manage_roles:
            return "❌ البوت ما عنده صلاحية **إدارة الرتب**، كلّم الإدارة."
        anchor, err = await get_anchor(guild)
        if err:
            return err

    # ── فحوصات الملكية ──
    if kind == "private":
        if await db.get_asset(gid, uid, "private"):
            return "❌ أنت تملك رتبة خاصة بالفعل (مسموح وحدة فقط)."
    elif kind == "family":
        owned = await db.get_asset(gid, uid, "group")
        if owned:
            return f"❌ أنت تملك {KIND_AR[owned['kind']]} بالفعل (مسموح عائلة وحدة فقط)."
    else:  # clan = ترقية
        group = await db.get_asset(gid, uid, "group")
        if not group:
            return "❌ الكلان ترقية للعائلة، لازم تشتري **عائلة** أول."
        if group["kind"] == "clan":
            return "❌ عائلتك مترقية لكلان بالفعل."
        if await db.has_deputy_post(gid, uid):
            return "❌ أنت نائب في عائلة/كلان، لازم تتخلى عن النيابة أول (`/resign`) عشان تقدر ترقّي عائلتك لكلان."

    # ── الخصم ──
    if not await db.spend_credits(gid, uid, price):
        return f"❌ رصيدك ما يكفي. السعر: **{money(price)}**"

    # ── ترقية الكلان: بس نغير النوع ──
    if kind == "clan":
        try:
            await db.set_asset_kind(group["id"], "clan")
        except Exception as e:
            await _refund(gid, uid, price)
            return f"❌ صار خطأ، تم استرجاع فلوسك.\n`{e}`"
        role = guild.get_role(group["role_id"])
        return f"⚔️ تمت ترقية عائلتك إلى **كلان**{f' ({role.mention})' if role else ''}! (-{money(price)})"

    # ── إنشاء الرتبة (تحت رتبة المرجع إذا الأدمن حددها) ──
    name = member.display_name[:32] if kind == "private" else f"عائلة {member.display_name}"[:32]
    role = None
    try:
        role = await guild.create_role(name=name, reason=f"شراء {KIND_AR[kind]} من المتجر ({member})")
        if anchor:
            try:
                await role.edit(position=anchor.position, reason="وضع الرتبة تحت رتبة المتجر")
            except discord.HTTPException:
                pass   # تبقى الرتبة بأسفل القائمة، ما تأثر على الشراء
        await member.add_roles(role, reason="شراء من المتجر")
    except discord.HTTPException as e:
        await _refund(gid, uid, price)
        if role:
            try:
                await role.delete(reason="فشل الشراء")
            except Exception:
                pass
        return f"❌ ما قدرت أنشئ الرتبة (تأكد إن رتبة البوت فوق الرتب). تم استرجاع فلوسك.\n`{e}`"

    row = await db.create_asset(gid, uid, slot_of(kind), kind, role.id)
    if row is None:   # سباق: اشترى مرتين بنفس اللحظة
        try:
            await role.delete(reason="شراء مكرر")
        except Exception:
            pass
        await _refund(gid, uid, price)
        return "❌ أنت تملك واحدة بالفعل. تم استرجاع فلوسك."

    extra = "\nعدّل اسمها بـ `/role` (أول تعديل مجاني)."
    if kind != "private":
        extra += "\nادعُ أعضاء بـ `/invite`، وعيّن نوابك من `/role`، وترقّها لكلان من `/shop`."
    return f"{KIND_EMOJI[kind]} تم شراء **{KIND_AR[kind]}** {role.mention} بـ **{money(price)}**!{extra}"


# ═══════════════════════════ واجهة المتجر ═══════════════════════════
class ConfirmBuyView(discord.ui.View):
    def __init__(self, user_id: int, kind: str):
        super().__init__(timeout=60)
        self.user_id, self.kind = user_id, kind

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await reply(interaction, "❌ هذا مو لك.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="تأكيد الشراء", style=discord.ButtonStyle.success, emoji="✅")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        text = await do_purchase(interaction, self.kind)
        await interaction.edit_original_response(content=text, embed=None, view=None)

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await edit_reply(interaction, content="تم الإلغاء.", embed=None, view=None)


class ShopView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        for kind, style in (("private", discord.ButtonStyle.primary), ("family", discord.ButtonStyle.success),
                            ("clan", discord.ButtonStyle.danger)):
            label = f"{KIND_AR[kind]} — {PRICES[kind]:,}" if kind != "clan" else f"ترقية لكلان — {PRICES[kind]:,}"
            b = discord.ui.Button(label=label, style=style, emoji=KIND_EMOJI[kind])
            b.callback = self._make_cb(kind)
            self.add_item(b)

    def _make_cb(self, kind: str):
        async def cb(interaction: discord.Interaction):
            desc = {"private": "رتبة خاصة فيك لحالك.",
                    "family": "عائلة تقدر تدعو لها أعضاء.",
                    "clan": "ترقية عائلتك الحالية إلى كلان."}[kind]
            emb = discord.Embed(color=discord.Color.gold(), title=f"{KIND_EMOJI[kind]} {KIND_AR[kind]}",
                                description=f"{desc}\nالسعر: **{money(PRICES[kind])}**\n\nتأكد من الشراء:")
            await reply(interaction, embed=emb, view=ConfirmBuyView(interaction.user.id, kind), ephemeral=True)
        return cb


# ═══════════════════════════ الدعوات ═══════════════════════════
class InviteView(discord.ui.View):
    def __init__(self, inviter: discord.Member, target: discord.Member, asset_id: int):
        super().__init__(timeout=INVITE_EXPIRE)
        self.inviter, self.target, self.asset_id = inviter, target, asset_id
        self.interaction: Optional[discord.Interaction] = None   # رسالة الدعوة الأصلية

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.target.id:
            await reply(interaction, "❌ هذي الدعوة مو لك.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        if self.interaction:
            try:
                await self.interaction.edit_original_response(content=f"⌛ انتهت دعوة {self.target.mention}.", embed=None,
                                                              view=None, allowed_mentions=NO_PINGS)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="قبول", style=discord.ButtonStyle.success, emoji="✅")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        gid = interaction.guild_id
        asset = await db.get_asset_by_id(gid, self.asset_id)
        role = interaction.guild.get_role(asset["role_id"]) if asset else None
        if not asset or not role:
            return await edit_reply(interaction, content="❌ هذي العائلة/الكلان ما عاد موجودة.", embed=None, view=None)
        if not await db.add_asset_member(gid, asset["id"], self.target.id):
            return await edit_reply(interaction, content="❌ أنت بالفعل عضو فيها.", embed=None, view=None)
        try:
            await self.target.add_roles(role, reason="قبول دعوة عائلة/كلان")
        except discord.HTTPException:
            await db.remove_asset_member(gid, self.target.id, asset["id"])
            return await edit_reply(interaction, content="❌ ما قدرت أعطيك الرتبة (صلاحيات البوت).", embed=None, view=None)
        await edit_reply(interaction, content=f"✅ {self.target.mention} انضم إلى {role.mention}! 🎉",
                         embed=None, view=None, allowed_mentions=NO_PINGS)

    @discord.ui.button(label="رفض", style=discord.ButtonStyle.danger, emoji="✖️")
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await edit_reply(interaction, content=f"❌ {self.target.mention} رفض دعوة {self.inviter.mention}.",
                         embed=None, view=None, allowed_mentions=NO_PINGS)


def group_label(guild: discord.Guild, row) -> str:
    role = guild.get_role(row["role_id"])
    return f"{KIND_AR[row['kind']]}: {role.name if role else row['id']}"


def group_choices(guild: discord.Guild, rows, current: str):
    out = []
    for r in rows:
        label = group_label(guild, r)
        if current.lower() in label.lower():
            out.append(app_commands.Choice(name=label[:100], value=str(r["id"])))
    return out[:25]


async def pick_group(interaction: discord.Interaction, rows, value: Optional[str], empty_msg: str):
    """يختار العائلة/الكلان من القائمة، أو يرد بخطأ ويرجع None."""
    if not rows:
        await reply(interaction, empty_msg, ephemeral=True)
        return None
    if value:
        for r in rows:
            if str(r["id"]) == value:
                return r
        await reply(interaction, "❌ اختيار غير صحيح، اختر من القائمة.", ephemeral=True)
        return None
    if len(rows) > 1:
        await reply(interaction, "❌ أنت في أكثر من عائلة/كلان، حدد وحدة من خيار `group`.", ephemeral=True)
        return None
    return rows[0]


# ═══════════════════════════ الكوج ═══════════════════════════
class Shop(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._invite_times = {}    # (guild, user, asset) -> [أوقات الدعوات]
        self._invite_ban = {}      # (guild, asset) -> وقت انتهاء الحظر (على العائلة/الكلان كلها)
        self._pending = set()      # (asset_id, target_id) دعوات معلقة
        self._trig_cd = {}         # (guild, channel, trigger) -> آخر استخدام

    # ───────────── /shop ─────────────
    @app_commands.command(name="shop", description="متجر السيرفر: رتبة خاصة، عائلة، كلان")
    @app_commands.guild_only()
    async def shop(self, interaction: discord.Interaction):
        eco = await db.get_economy_data(interaction.guild_id, interaction.user.id)
        emb = discord.Embed(title="🛒 متجر السيرفر", color=discord.Color.gold(),
                            description=f"رصيدك: **{money(eco['credits'])}**\nاضغط على المنتج اللي تبيه 👇")
        emb.add_field(name=f"{KIND_EMOJI['private']} رتبة خاصة — {money(PRICES['private'])}",
                      value="رتبة باسمك لك وحدك. (وحدة لكل شخص)", inline=False)
        emb.add_field(name=f"{KIND_EMOJI['family']} عائلة — {money(PRICES['family'])}",
                      value="رتبة عائلة تدعو لها أعضاء بـ `/invite`، وتعيّن نائبين من `/role`. (وحدة لكل شخص)", inline=False)
        emb.add_field(name=f"{KIND_EMOJI['clan']} كلان — {money(PRICES['clan'])}",
                      value="ترقية لعائلتك (لازم تشتري العائلة أول).", inline=False)
        emb.set_footer(text=f"تعديل الرتبة بـ /role: أول مرة مجاناً، بعدها {EDIT_COST:,} كل تعديل")
        await reply(interaction, embed=emb, view=ShopView(), ephemeral=True)

    # ───────────── /role ─────────────
    @app_commands.command(name="role", description="تعديل رتبتك/عائلتك: الاسم والاختصار وتعيين النواب")
    @app_commands.guild_only()
    @app_commands.describe(type="أي رتبة تبي تعدّل", name="الاسم الجديد للرتبة",
                           shortcut="الاختصار اللي يكتبه أصحاب الرتبة (مثل: ويبو)",
                           shortcut_reply="رد البوت على الاختصار",
                           add_deputy="تعيين نائب (لازم يكون عضو في العائلة/الكلان) — مجاني",
                           remove_deputy="إزالة نائب — مجاني")
    @app_commands.choices(type=[app_commands.Choice(name="الرتبة الخاصة", value="private"),
                                app_commands.Choice(name="العائلة / الكلان", value="group")])
    async def role(self, interaction: discord.Interaction, type: app_commands.Choice[str],
                   name: Optional[str] = None, shortcut: Optional[str] = None, shortcut_reply: Optional[str] = None,
                   add_deputy: Optional[discord.Member] = None, remove_deputy: Optional[discord.Member] = None):
        gid, uid = interaction.guild_id, interaction.user.id
        asset = await db.get_asset(gid, uid, type.value)
        if not asset:
            what = "رتبة خاصة" if type.value == "private" else "عائلة"
            return await reply(interaction, f"❌ ما عندك {what}. اشتريها من `/shop`.", ephemeral=True)
        role = interaction.guild.get_role(asset["role_id"])
        if not role:
            return await reply(interaction, "❌ الرتبة انحذفت من السيرفر.", ephemeral=True)

        next_cost = 0 if asset["edits_used"] == 0 else EDIT_COST
        deputies = await db.get_asset_deputies(asset["id"]) if type.value == "group" else []

        # بدون خيارات: عرض الحالة
        if all(v is None for v in (name, shortcut, shortcut_reply, add_deputy, remove_deputy)):
            emb = discord.Embed(title=f"{KIND_EMOJI[asset['kind']]} {KIND_AR[asset['kind']]}: {role.name}",
                                color=role.color if role.color.value else discord.Color.blurple())
            emb.add_field(name="الاختصار", value=f"`{asset['trigger_text']}`" if asset["trigger_text"] else "—", inline=True)
            emb.add_field(name="الرد", value=(asset["trigger_reply"][:200] or "—"), inline=True)
            emb.add_field(name="تكلفة التعديل القادم", value="مجاني 🎁" if next_cost == 0 else money(next_cost), inline=False)
            if type.value == "group":
                emb.add_field(name=f"النواب ({len(deputies)}/{MAX_DEPUTIES})",
                              value=" ".join(f"<@{d}>" for d in deputies) or "—", inline=False)
            return await reply(interaction, embed=emb, ephemeral=True)

        # ── التحقق من النواب (مجاني) ──
        dep_actions = []
        if add_deputy or remove_deputy:
            if type.value != "group":
                return await reply(interaction, "❌ النواب للعائلة/الكلان فقط.", ephemeral=True)
            if add_deputy:
                if add_deputy.bot or add_deputy.id == uid:
                    return await reply(interaction, "❌ اختر عضو ثاني (مو بوت ولا نفسك).", ephemeral=True)
                ms = await db.get_membership(asset["id"], add_deputy.id)
                if not ms:
                    return await reply(interaction, "❌ لازم يكون عضو في عائلتك/كلانك أول (ادعه بـ `/invite`).", ephemeral=True)
                if ms["deputy"]:
                    return await reply(interaction, "❌ هو نائب بالفعل.", ephemeral=True)
                if len(deputies) >= MAX_DEPUTIES:
                    return await reply(interaction, f"❌ الحد الأقصى **{MAX_DEPUTIES}** نواب، أزل نائب أول.", ephemeral=True)
                dep_actions.append((add_deputy, True))
            if remove_deputy:
                ms = await db.get_membership(asset["id"], remove_deputy.id)
                if not ms or not ms["deputy"]:
                    return await reply(interaction, "❌ هذا العضو مو نائب عندك.", ephemeral=True)
                dep_actions.append((remove_deputy, False))

        # ── التحقق من تعديل الرتبة ──
        wants_edit = any(v is not None for v in (name, shortcut, shortcut_reply))
        new_trigger = new_reply = None
        if name is not None:
            name = name.strip()
            if not (1 <= len(name) <= 32):
                return await reply(interaction, "❌ اسم الرتبة من 1 إلى 32 حرف.", ephemeral=True)
        if shortcut is not None:
            new_trigger = shortcut.strip()
            if not (1 <= len(new_trigger) <= 25):
                return await reply(interaction, "❌ الاختصار من 1 إلى 25 حرف.", ephemeral=True)
            low = new_trigger.lower()
            if low.startswith(("z.", "zc.", "/")):
                return await reply(interaction, "❌ هذا الاختصار محجوز لأوامر البوت.", ephemeral=True)
            owner_id = await db.trigger_owner(gid, new_trigger)
            if owner_id and owner_id != asset["id"]:
                return await reply(interaction, "❌ هذا الاختصار مستخدم عند شخص ثاني.", ephemeral=True)
        if shortcut_reply is not None:
            new_reply = shortcut_reply.strip()
            if not (1 <= len(new_reply) <= 500):
                return await reply(interaction, "❌ الرد من 1 إلى 500 حرف.", ephemeral=True)
        if (new_trigger and not (new_reply or asset["trigger_reply"])) or (new_reply and not (new_trigger or asset["trigger_text"])):
            return await reply(interaction, "❌ الاختصار لازم يكون معه رد (حدد `shortcut` و `shortcut_reply` مع بعض).", ephemeral=True)

        lines = []
        if wants_edit:
            # ── الخصم (أول تعديل مجاني) ──
            if next_cost and not await db.spend_credits(gid, uid, next_cost):
                return await reply(interaction, f"❌ التعديل يكلف **{money(next_cost)}** ورصيدك ما يكفي.", ephemeral=True)
            try:
                if name is not None and name != role.name:
                    await role.edit(name=name, reason=f"تعديل من صاحب الرتبة ({interaction.user})")
                await db.update_asset_edit(gid, asset["id"], trigger=new_trigger, reply_text=new_reply)
            except Exception as e:
                if next_cost:
                    await _refund(gid, uid, next_cost)
                return await reply(interaction, f"❌ فشل التعديل{' وتم استرجاع فلوسك' if next_cost else ''}.\n`{e}`", ephemeral=True)
            cost_txt = "مجاني 🎁" if next_cost == 0 else f"-{money(next_cost)}"
            lines.append(f"✅ تم تحديث {role.mention} ({cost_txt}). التعديل القادم يكلف **{money(EDIT_COST)}**.")

        for m, flag in dep_actions:
            await db.set_deputy(asset["id"], m.id, flag)
            lines.append(f"{'🎖️ تم تعيين' if flag else '➖ تمت إزالة'} {m.mention} {'نائباً' if flag else 'من النيابة'}.")

        await reply(interaction, "\n".join(lines), ephemeral=True, allowed_mentions=NO_PINGS)

    # ───────────── /invite ─────────────
    @app_commands.command(name="invite", description="دعوة عضو إلى العائلة/الكلان (للمالك ونوابه) — يقبل أو يرفض")
    @app_commands.guild_only()
    @app_commands.describe(member="العضو اللي تبي تدعوه", group="العائلة/الكلان (إذا أنت مسؤول في أكثر من وحدة)")
    async def invite(self, interaction: discord.Interaction, member: discord.Member, group: Optional[str] = None):
        gid, uid = interaction.guild_id, interaction.user.id
        now = time.time()

        rows = await db.get_invite_groups(gid, uid)
        asset = await pick_group(interaction, rows, group,
                                 "❌ ما عندك صلاحية دعوة: لازم تكون مالك عائلة/كلان أو نائب. اشترِ عائلة من `/shop`.")
        if not asset:
            return

        ban_key = (gid, asset["id"])
        until = self._invite_ban.get(ban_key, 0)
        if until > now:
            mins, secs = divmod(int(until - now), 60)
            return await reply(interaction, f"🚫 العائلة/الكلان محظورة من إرسال الدعوات لمدة `{mins}د {secs}ث` (سبام).",
                               ephemeral=True)

        if member.bot or member.id == uid or member.id == asset["owner_id"]:
            return await reply(interaction, "❌ اختر عضو ثاني (مو بوت ولا نفسك ولا المالك).", ephemeral=True)
        if await db.get_membership(asset["id"], member.id):
            return await reply(interaction, "❌ هذا العضو بالفعل في العائلة/الكلان.", ephemeral=True)
        if (asset["id"], member.id) in self._pending:
            return await reply(interaction, "⏳ فيه دعوة معلقة لهذا العضو بالفعل.", ephemeral=True)
        role = interaction.guild.get_role(asset["role_id"])
        if not role:
            return await reply(interaction, "❌ رتبة العائلة انحذفت من السيرفر.", ephemeral=True)

        # حد الدعوات: 3 من نفس الشخص خلال دقيقة => حظر 10 دقائق على العائلة/الكلان كلها (المالك والنواب)
        key = (gid, uid, asset["id"])
        times = [t for t in self._invite_times.get(key, []) if now - t < INVITE_WINDOW]
        times.append(now)
        self._invite_times[key] = times
        banned_now = len(times) >= INVITE_LIMIT
        if banned_now:
            self._invite_ban[ban_key] = now + INVITE_BAN_SECONDS
            self._invite_times[key] = []

        view = InviteView(interaction.user, member, asset["id"])
        self._pending.add((asset["id"], member.id))
        emb = discord.Embed(color=discord.Color.green(), title=f"{KIND_EMOJI[asset['kind']]} دعوة إلى {role.name}",
                            description=f"{interaction.user.mention} يدعوك للانضمام إلى {role.mention}\n"
                                        f"عندك **5 دقائق** للقبول أو الرفض.")
        await reply(interaction, content=member.mention, embed=emb, view=view,
                    allowed_mentions=discord.AllowedMentions(users=[member]))
        view.interaction = interaction
        if banned_now:
            await interaction.followup.send(
                f"🚫 أرسلت {INVITE_LIMIT} دعوات بأقل من دقيقة، تم حظر **{role.name}** من الدعوات لمدة **10 دقائق** "
                f"(يشمل المالك والنواب).", ephemeral=True)
        await view.wait()
        self._pending.discard((asset["id"], member.id))

    @invite.autocomplete("group")
    async def invite_group_ac(self, interaction: discord.Interaction, current: str):
        rows = await db.get_invite_groups(interaction.guild_id, interaction.user.id)
        return group_choices(interaction.guild, rows, current)

    # ───────────── /leave و /resign و /kick_member ─────────────
    @app_commands.command(name="leave", description="الخروج من عائلة/كلان أنت عضو فيها")
    @app_commands.guild_only()
    @app_commands.describe(group="العائلة/الكلان (إذا أنت عضو في أكثر من وحدة)")
    async def leave(self, interaction: discord.Interaction, group: Optional[str] = None):
        gid = interaction.guild_id
        rows = await db.get_member_groups(gid, interaction.user.id)
        asset = await pick_group(interaction, rows, group, "❌ أنت مو عضو في أي عائلة/كلان.")
        if not asset:
            return
        await db.remove_asset_member(gid, interaction.user.id, asset["id"])
        role = interaction.guild.get_role(asset["role_id"])
        if role:
            try:
                await interaction.user.remove_roles(role, reason="خروج من العائلة/الكلان")
            except discord.HTTPException:
                pass
        await reply(interaction, "✅ تم خروجك.", ephemeral=True)

    @leave.autocomplete("group")
    async def leave_group_ac(self, interaction: discord.Interaction, current: str):
        rows = await db.get_member_groups(interaction.guild_id, interaction.user.id)
        return group_choices(interaction.guild, rows, current)

    @app_commands.command(name="resign", description="التخلي عن النيابة في عائلة/كلان (تبقى عضو)")
    @app_commands.guild_only()
    @app_commands.describe(group="العائلة/الكلان (إذا أنت نائب في أكثر من وحدة)")
    async def resign(self, interaction: discord.Interaction, group: Optional[str] = None):
        gid = interaction.guild_id
        rows = await db.get_member_groups(gid, interaction.user.id, deputy_only=True)
        asset = await pick_group(interaction, rows, group, "❌ أنت مو نائب في أي عائلة/كلان.")
        if not asset:
            return
        await db.set_deputy(asset["id"], interaction.user.id, False)
        await reply(interaction, "✅ تخليت عن النيابة، وتقدر ترقّي عائلتك لكلان الحين إذا ما عندك نيابة ثانية.",
                    ephemeral=True)

    @resign.autocomplete("group")
    async def resign_group_ac(self, interaction: discord.Interaction, current: str):
        rows = await db.get_member_groups(interaction.guild_id, interaction.user.id, deputy_only=True)
        return group_choices(interaction.guild, rows, current)

    @app_commands.command(name="kick_member", description="طرد عضو من عائلتك/كلانك (للمالك فقط)")
    @app_commands.guild_only()
    async def kick_member(self, interaction: discord.Interaction, member: discord.Member):
        gid = interaction.guild_id
        asset = await db.get_asset(gid, interaction.user.id, "group")
        if not asset:
            return await reply(interaction, "❌ ما عندك عائلة/كلان.", ephemeral=True)
        if not await db.get_membership(asset["id"], member.id):
            return await reply(interaction, "❌ هذا العضو مو في عائلتك.", ephemeral=True)
        await db.remove_asset_member(gid, member.id, asset["id"])
        role = interaction.guild.get_role(asset["role_id"])
        if role:
            try:
                await member.remove_roles(role, reason="طرد من العائلة/الكلان")
            except discord.HTTPException:
                pass
        await reply(interaction, f"✅ تم طرد {member.mention}.", ephemeral=True, allowed_mentions=NO_PINGS)

    # ───────────── اختصارات الرتب (يرد البوت لما صاحب الرتبة يكتب الاختصار) ─────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not message.content or len(message.content) > 40:
            return
        triggers = await db.get_triggers(message.guild.id)
        hit = triggers.get(message.content.strip().lower())
        if not hit:
            return
        reply_text, _, role_id = hit
        # الاختصار لأصحاب الرتبة فقط (المالك + أعضاء العائلة/الكلان)
        if not any(r.id == role_id for r in getattr(message.author, "roles", [])):
            return
        key = (message.guild.id, message.channel.id, message.content.strip().lower())
        now = time.time()
        if now - self._trig_cd.get(key, 0) < TRIGGER_COOLDOWN:
            return
        self._trig_cd[key] = now
        if len(self._trig_cd) > 5000:
            self._trig_cd = {k: v for k, v in self._trig_cd.items() if now - v < 60}
        text = fmt_vars(reply_text, {"user": message.author.mention, "name": message.author.display_name,
                                     "server": message.guild.name})
        try:
            await message.channel.send(text[:2000], allowed_mentions=discord.AllowedMentions(users=[message.author]))
        except discord.HTTPException:
            pass

    # ───────────── تنظيف ─────────────
    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        await db.delete_assets_by_role(role.guild.id, role.id)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        # يطلع من كل العائلات/الكلانات. لو كان مالك عائلة تبقى عائلته وينوبها نوابه (يدعون ويديرون الأعضاء).
        await db.remove_asset_member(member.guild.id, member.id)


async def setup(bot):
    await bot.add_cog(Shop(bot))
