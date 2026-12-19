"""
متجر السيرفر: رتبة خاصة / عائلة / كلان.

القواعد:
  • كل شخص يقدر يملك رتبة خاصة + عائلة + كلان بنفس الوقت (وحدة من كل نوع)، وكلها مستقلة.
  • العضو يقدر ينضم لأكثر من عائلة/كلان.
  • العائلة تنضم كاملة لكلان بموافقة صاحب الكلان، والعضو يقدر يطلب الانضمام لحاله (بموافقته أيضاً).
  • /role  : لوحة تحكم (اسم الرتبة، الاختصار، النواب، تعليمات). أول تعديل مجاني، بعدها 10k.
  • الاختصار: كلمة وحدة لكل رتبة، وعدد الردود: رتبة خاصة 5 • عائلة 10 • كلان 15 (يختار البوت رد عشوائي).
    إضافة/تعديل رد أو تغيير الكلمة = تعديل، والحذف مجاني. يشتغل بس لأصحاب الرتبة.
  • الدعوة: المالك أو نوابه يدعون عضو (يقبل أو يرفض). 3 دعوات بأقل من دقيقة = حظر 10 دقائق.
  • الرتبة الجديدة تنشأ ثم ترفع: تحت رتبة المرجع (من /dashboard ← المتجر)، وبدونها تحت رتبة البوت مباشرة.
"""
import asyncio
import random
import time
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from database import db, reply, edit_reply, fmt_vars

PRICES = {"private": 30_000, "family": 150_000, "clan": 500_000}
EDIT_COST = 10_000
MAX_DEPUTIES = 2
SHORTCUT_LIMITS = {"private": 5, "family": 10, "clan": 15}   # أقصى عدد ردود لكل نوع رتبة
KIND_AR = {"private": "رتبة خاصة", "family": "عائلة", "clan": "كلان"}
KIND_EMOJI = {"private": "💎", "family": "🏠", "clan": "⚔️"}

INVITE_LIMIT = 3            # عدد الدعوات
INVITE_WINDOW = 60          # خلال كم ثانية
INVITE_BAN_SECONDS = 600    # مدة الحظر (10 دقائق)
INVITE_EXPIRE = 300         # الدعوة تنتهي بعد 5 دقائق
JOIN_COOLDOWN = 60          # ثواني بين طلبات الانضمام لنفس الشخص
TRIGGER_COOLDOWN = 5        # ثواني بين كل رد اختصار بنفس القناة

NO_PINGS = discord.AllowedMentions.none()


def shortcut_limit(kind: str) -> int:
    return SHORTCUT_LIMITS.get(kind, 1)


def slot_of(kind: str) -> str:
    return kind   # كل نوع له خانته المستقلة: private / family / clan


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


async def place_role(guild: discord.Guild, role: discord.Role, anchor) -> bool:
    """يرفع الرتبة بعد إنشائها: تحت رتبة المرجع، أو تحت رتبة البوت مباشرة لو ما فيه مرجع."""
    target = anchor.position if anchor else guild.me.top_role.position - 1
    if target < 1:
        return False
    try:
        await role.edit(position=target, reason="رفع رتبة المتجر")
        return True
    except discord.HTTPException:
        return False


async def do_purchase(interaction: discord.Interaction, kind: str) -> str:
    """ينفذ الشراء ويرجع نص النتيجة."""
    guild, member = interaction.guild, interaction.user
    gid, uid = guild.id, member.id
    price = PRICES[kind]

    if not guild.me.guild_permissions.manage_roles:
        return "❌ البوت ما عنده صلاحية **إدارة الرتب**، كلّم الإدارة."
    anchor, err = await get_anchor(guild)
    if err:
        return err
    if await db.get_asset(gid, uid, kind):
        return f"❌ أنت تملك {KIND_AR[kind]} بالفعل (مسموح وحدة من كل نوع)."

    if not await db.spend_credits(gid, uid, price):
        return f"❌ رصيدك ما يكفي. السعر: **{money(price)}**"

    name = member.display_name[:32] if kind == "private" else f"{KIND_AR[kind]} {member.display_name}"[:32]
    role = None
    try:
        role = await guild.create_role(name=name, reason=f"شراء {KIND_AR[kind]} من المتجر ({member})")
        raised = await place_role(guild, role, anchor)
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

    for k in ("shop_buy", f"shop_{kind}"):
        h = getattr(db, "ach_hook", None)
        if h:
            await h(gid, uid, k, 1, interaction.channel)
    db.note(gid, f"🛒 شراء {KIND_AR[kind]} (المتجر)", f"العضو <@{uid}> اشترى {role.mention} بـ {money(price)}", uid)
    extra = "\nعدّل اسمها واختصارك بـ `/role` (أول تعديل مجاني)."
    if kind != "private":
        extra += "\nادعُ أعضاء وعيّن نوابك من `/role`."
    if not raised:
        extra += "\n⚠️ ما قدرت أرفع الرتبة فوق، خل الإدارة ترفعها أو تحدد رتبة المرجع من `/dashboard`."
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
            label = f"{KIND_AR[kind]} — {PRICES[kind]:,}"
            b = discord.ui.Button(label=label, style=style, emoji=KIND_EMOJI[kind])
            b.callback = self._make_cb(kind)
            self.add_item(b)

    def _make_cb(self, kind: str):
        async def cb(interaction: discord.Interaction):
            desc = {"private": "رتبة خاصة فيك لحالك.",
                    "family": "عائلة تقدر تدعو لها أعضاء.",
                    "clan": "كلان تقدر تدعو له أعضاء، وتنضم له العائلات (بموافقتك)."}[kind]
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


class JoinRequestView(discord.ui.View):
    """طلب انضمام لكلان: عضو لحاله، أو عائلة كاملة. القرار لصاحب الكلان."""
    def __init__(self, clan_id: int, owner_id: int, requester: discord.Member, family_id: Optional[int]):
        super().__init__(timeout=INVITE_EXPIRE)
        self.clan_id, self.owner_id, self.requester, self.family_id = clan_id, owner_id, requester, family_id
        self.interaction: Optional[discord.Interaction] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await reply(interaction, "❌ القرار لصاحب الكلان فقط.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        if self.interaction:
            try:
                await self.interaction.edit_original_response(content="⌛ انتهى الطلب.", embed=None, view=None,
                                                              allowed_mentions=NO_PINGS)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="قبول", style=discord.ButtonStyle.success, emoji="✅")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        guild, gid = interaction.guild, interaction.guild_id
        clan = await db.get_asset_by_id(gid, self.clan_id)
        role = guild.get_role(clan["role_id"]) if clan else None
        if not clan or not role:
            return await edit_reply(interaction, content="❌ الكلان ما عاد موجود.", embed=None, view=None)
        ids = [self.requester.id]
        if self.family_id:
            fam = await db.get_asset_by_id(gid, self.family_id)
            if not fam:
                return await edit_reply(interaction, content="❌ العائلة ما عادت موجودة.", embed=None, view=None)
            ids = [fam["owner_id"]] + await db.get_asset_members(gid, fam["id"])
        joined = 0
        _hook = getattr(db, "ach_hook", None)
        for uid in dict.fromkeys(ids):
            m = guild.get_member(uid)
            if not m or m.bot or uid == clan["owner_id"]:
                continue
            if not await db.add_asset_member(gid, clan["id"], uid):
                continue
            try:
                await m.add_roles(role, reason="انضمام لكلان")
                joined += 1
                if _hook:
                    await _hook(gid, uid, "group_join", 1, interaction.channel)
            except discord.HTTPException:
                await db.remove_asset_member(gid, uid, clan["id"])
        who = "عائلة " + self.requester.mention if self.family_id else self.requester.mention
        await edit_reply(interaction, content=f"✅ تم قبول {who} في {role.mention}! انضم **{joined}** عضو 🎉",
                         embed=None, view=None, allowed_mentions=NO_PINGS)

    @discord.ui.button(label="رفض", style=discord.ButtonStyle.danger, emoji="✖️")
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await edit_reply(interaction, content=f"❌ تم رفض طلب {self.requester.mention}.", embed=None, view=None,
                         allowed_mentions=NO_PINGS)


# ═══════════════════════════ لوحة تحكم /role ═══════════════════════════
def fmt_cost(cost: int) -> str:
    return "مجاني 🎁" if cost == 0 else money(cost)


HELP_TEXT = (
    "**✏️ تعديل الاسم**\n"
    "يغيّر اسم الرتبة في السيرفر (من 1 إلى 32 حرف).\n\n"
    "**⚡ الاختصار**\n"
    "لكل رتبة **كلمة وحدة** ومعها عدة **ردود**. لما أي شخص **يملك الرتبة** يكتب الكلمة في الشات، "
    "البوت يرد عليه بواحد من الردود **عشوائياً**. غير أصحاب الرتبة ما يرد عليهم.\n"
    "• **مثال:** الكلمة: `صباح` ← الرد: `صباح النور {user} ☀️`\n"
    f"• عدد الردود: رتبة خاصة **{SHORTCUT_LIMITS['private']}** • عائلة **{SHORTCUT_LIMITS['family']}** • "
    f"كلان **{SHORTCUT_LIMITS['clan']}**\n"
    "• تقدر تستخدم في الرد: `{user}` منشن الكاتب • `{name}` اسمه • `{server}` اسم السيرفر\n"
    "• الكلمة ما تتكرر عند شخص ثاني، ولا تبدأ بـ `Z.` أو `/`\n\n"
    f"**💰 التكلفة**\n"
    f"أول تعديل مجاني، وكل تعديل بعده **{EDIT_COST:,}**. تغيير الاسم أو الكلمة أو إضافة/تعديل رد يحسب تعديل. "
    "حذف الرد وإدارة النواب **مجانية** وما تحسب.\n\n"
    "**🎖️ النواب** *(عائلة/كلان فقط)*\n"
    f"• حد أقصى **{MAX_DEPUTIES}** نواب، ولازم يكونون أعضاء أول (ادعهم بـ `/role`)\n"
    "• النائب يقدر يدعو أعضاء بـ `/role`\n"
    "• إذا العائلة/الكلان انحظرت دعوات (سبام) ينحظر النواب معها\n"
    "• لو طلعت من السيرفر، نوابك يكملون يدعون\n\n"
    "**📨 الأعضاء**\n"
    "الدعوة والطرد من `/role` (الطرد للمالك فقط)، والعضو يطلع بنفسه من `/role`.\n\n"
    "**🎨 المظهر**\n"
    "لون من القائمة أو HEX. لو السيرفر فيه بوست: تدرج لونين وهولوغرافي وأيقونة للرتبة. يحسب تعديل، وإزالة الأيقونة مجانية.\n\n"
    "**↕️ الترتيب**\n"
    "تحرك رتبك المملوكة فوق وتحت بعض (مجاني).\n\n"
    "**⚔️ الكلان**\n"
    "كلان مستقل عن العائلة (تشتريه بدون ما تحتاج عائلة). العائلة تنضم كاملة لكلان، أو العضو يطلب الانضمام "
    "لحاله، من `/role`، وصاحب الكلان يوافق أو يرفض."
)


async def _charge_edit(gid: int, uid: int, asset):
    """يخصم تكلفة التعديل (أول تعديل مجاني). يرجع التكلفة، أو None إذا الرصيد ما يكفي."""
    cost = 0 if asset["edits_used"] == 0 else EDIT_COST
    if cost and not await db.spend_credits(gid, uid, cost):
        return None
    return cost


def _edit_done_msg(cost: int, what: str) -> str:
    return f"✅ {what} ({'مجاني 🎁' if cost == 0 else '-' + money(cost)}). التعديل القادم: **{fmt_cost(EDIT_COST)}**."


async def apply_edit(guild: discord.Guild, member: discord.Member, slot: str, name: str):
    """تغيير اسم الرتبة: يتحقق، يخصم (أول تعديل مجاني)، ويطبق. يرجع (نجح؟, رسالة)."""
    gid, uid = guild.id, member.id
    asset = await db.get_asset(gid, uid, slot)
    if not asset:
        return False, "❌ ما عاد عندك هذي الرتبة."
    role = guild.get_role(asset["role_id"])
    if not role:
        return False, "❌ الرتبة انحذفت من السيرفر."

    name = name.strip()
    if not (1 <= len(name) <= 32):
        return False, "❌ اسم الرتبة من 1 إلى 32 حرف."
    if name == role.name:
        return True, "ℹ️ ما تغيّر شي، وما انخصم عليك شي."

    cost = await _charge_edit(gid, uid, asset)
    if cost is None:
        return False, f"❌ التعديل يكلف **{money(EDIT_COST)}** ورصيدك ما يكفي."
    try:
        await role.edit(name=name, reason=f"تعديل من صاحب الرتبة ({member})")
        await db.bump_asset_edit(gid, asset["id"])
    except Exception as e:
        if cost:
            await _refund(gid, uid, cost)
        return False, f"❌ فشل التعديل{' وتم استرجاع فلوسك' if cost else ''}.\n`{e}`"
    db.note(gid, "🏷️ تعديل اسم رتبة المتجر", f"العضو <@{uid}> غيّر اسم {role.mention} إلى `{name}`", uid)
    return True, _edit_done_msg(cost, "تم تحديث الاسم")


async def apply_trigger(guild: discord.Guild, member: discord.Member, slot: str, trigger: str):
    """تغيير كلمة الاختصار (تحسب تعديل). يرجع (نجح؟, رسالة)."""
    gid, uid = guild.id, member.id
    asset = await db.get_asset(gid, uid, slot)
    if not asset:
        return False, "❌ ما عاد عندك هذي الرتبة."
    trigger = trigger.strip()
    if not (1 <= len(trigger) <= 25):
        return False, "❌ الكلمة من 1 إلى 25 حرف."
    if trigger.lower().startswith(("z.", "zc.", "/")):
        return False, "❌ هذي الكلمة محجوزة لأوامر البوت."
    if trigger == (asset["trigger_text"] or ""):
        return True, "ℹ️ ما تغيّر شي، وما انخصم عليك شي."
    taken = await db.find_shortcut_by_trigger(gid, trigger)
    if taken and taken["asset_id"] != asset["id"]:
        return False, "❌ هذي الكلمة مستخدمة عند شخص ثاني."
    cost = await _charge_edit(gid, uid, asset)
    if cost is None:
        return False, f"❌ التعديل يكلف **{money(EDIT_COST)}** ورصيدك ما يكفي."
    try:
        if await db.set_asset_trigger(gid, asset["id"], trigger) != "ok":
            if cost:
                await _refund(gid, uid, cost)
            return False, "❌ هذي الكلمة مستخدمة عند شخص ثاني."
        await db.bump_asset_edit(gid, asset["id"])
    except Exception as e:
        if cost:
            await _refund(gid, uid, cost)
        return False, f"❌ فشل التعديل{' وتم استرجاع فلوسك' if cost else ''}.\n`{e}`"
    db.note(gid, "⚡ كلمة اختصار رتبة المتجر", f"العضو <@{uid}> غيّر كلمة اختصار {KIND_AR[asset['kind']]} إلى `{trigger}`", uid)
    return True, _edit_done_msg(cost, "تم تغيير الكلمة")


async def apply_reply(guild: discord.Guild, member: discord.Member, slot: str, reply_text: str,
                      trigger: Optional[str] = None, shortcut_id: Optional[int] = None):
    """إضافة رد (shortcut_id=None) أو تعديل رد موجود. لو الرتبة بدون كلمة لازم trigger. يرجع (نجح؟, رسالة)."""
    gid, uid = guild.id, member.id
    asset = await db.get_asset(gid, uid, slot)
    if not asset:
        return False, "❌ ما عاد عندك هذي الرتبة."
    reply_text = reply_text.strip()
    if not (1 <= len(reply_text) <= 500):
        return False, "❌ الرد من 1 إلى 500 حرف."
    limit = shortcut_limit(asset["kind"])
    cur = None
    if shortcut_id is None:
        if len(await db.get_asset_shortcuts(asset["id"])) >= limit:
            return False, f"❌ وصلت الحد الأقصى **{limit}** ردود. احذف رد أول."
    else:
        cur = await db.get_asset_shortcut(gid, asset["id"], shortcut_id)
        if not cur:
            return False, "❌ هذا الرد انحذف."
        if cur["trigger_reply"] == reply_text:
            return True, "ℹ️ ما تغيّر شي، وما انخصم عليك شي."

    need_trigger = not (asset["trigger_text"] or "")
    if need_trigger:   # أول رد: لازم كلمة. نتحقق منها قبل ما نخصم
        trigger = (trigger or "").strip()
        if not (1 <= len(trigger) <= 25) or trigger.lower().startswith(("z.", "zc.", "/")):
            return False, "❌ الكلمة من 1 إلى 25 حرف ولا تبدأ بـ `Z.` أو `/`."
        taken = await db.find_shortcut_by_trigger(gid, trigger)
        if taken and taken["asset_id"] != asset["id"]:
            return False, "❌ هذي الكلمة مستخدمة عند شخص ثاني."

    cost = await _charge_edit(gid, uid, asset)
    if cost is None:
        return False, f"❌ التعديل يكلف **{money(EDIT_COST)}** ورصيدك ما يكفي."
    try:
        if need_trigger and await db.set_asset_trigger(gid, asset["id"], trigger) != "ok":
            if cost:
                await _refund(gid, uid, cost)
            return False, "❌ هذي الكلمة مستخدمة عند شخص ثاني."
        word = trigger if need_trigger else asset["trigger_text"]
        if shortcut_id is None:
            st = await db.add_asset_shortcut(gid, asset["id"], word, reply_text, limit)
        else:
            st = await db.update_asset_shortcut(gid, asset["id"], shortcut_id, word, reply_text)
        if st != "ok":
            if cost:
                await _refund(gid, uid, cost)
            return False, {"limit": f"❌ وصلت الحد الأقصى **{limit}** ردود.",
                           "missing": "❌ هذا الرد انحذف."}.get(st, "❌ فشل الحفظ.")
        await db.bump_asset_edit(gid, asset["id"])
    except Exception as e:
        if cost:
            await _refund(gid, uid, cost)
        return False, f"❌ فشل التعديل{' وتم استرجاع فلوسك' if cost else ''}.\n`{e}`"
    db.note(gid, "⚡ رد اختصار رتبة المتجر", f"العضو <@{uid}> {'أضاف' if shortcut_id is None else 'عدّل'} رد اختصار ({KIND_AR[asset['kind']]})", uid)
    return True, _edit_done_msg(cost, "تمت إضافة الرد" if shortcut_id is None else "تم تعديل الرد")


class _PanelBase(discord.ui.View):
    def __init__(self, uid: int, slot: str):
        super().__init__(timeout=600)
        self.uid, self.slot = uid, slot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.uid:
            await reply(interaction, "❌ هذي اللوحة مو لك. اكتب `/role` تفتح لوحتك.", ephemeral=True)
            return False
        return True

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        import traceback
        traceback.print_exception(type(error), error, error.__traceback__)
        try:
            await reply(interaction, f"❌ حدث خطأ: `{str(error)[:150]}`", ephemeral=True)
        except Exception:
            pass

    def add_btn(self, label, cb, style=discord.ButtonStyle.secondary, row=None, emoji=None, disabled=False):
        b = discord.ui.Button(label=label, style=style, row=row, emoji=emoji, disabled=disabled)
        b.callback = cb
        self.add_item(b)
        return b


class _PanelModal(discord.ui.Modal):
    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        import traceback
        traceback.print_exception(type(error), error, error.__traceback__)
        try:
            await reply(interaction, f"❌ حدث خطأ: `{str(error)[:150]}`", ephemeral=True)
        except Exception:
            pass


class NameModal(_PanelModal, title="تعديل اسم الرتبة"):
    def __init__(self, slot: str, current: str, cost: int):
        super().__init__()
        self.slot = slot
        self.title = f"تعديل اسم الرتبة — {fmt_cost(cost)}"[:45]
        self.t_name = discord.ui.TextInput(label="الاسم الجديد (1-32 حرف)", max_length=32, default=current[:32])
        self.add_item(self.t_name)

    async def on_submit(self, interaction: discord.Interaction):
        ok, msg = await apply_edit(interaction.guild, interaction.user, self.slot, name=self.t_name.value)
        if not ok:
            return await reply(interaction, msg, ephemeral=True)
        await show_role_panel(interaction, self.slot, note=msg)


class TriggerModal(_PanelModal, title="كلمة الاختصار"):
    def __init__(self, slot: str, current: str, cost: int):
        super().__init__()
        self.slot = slot
        self.title = f"كلمة الاختصار — {fmt_cost(cost)}"[:45]
        self.t_trigger = discord.ui.TextInput(label="الكلمة اللي يكتبونها (مثل: صباح)", max_length=25,
                                              default=current or None)
        self.add_item(self.t_trigger)

    async def on_submit(self, interaction: discord.Interaction):
        ok, msg = await apply_trigger(interaction.guild, interaction.user, self.slot, self.t_trigger.value)
        if not ok:
            return await reply(interaction, msg, ephemeral=True)
        await show_shortcuts(interaction, self.slot, note=msg)


class ReplyModal(_PanelModal, title="رد الاختصار"):
    """إضافة رد جديد أو تعديل رد. لو الرتبة بدون كلمة يطلب الكلمة معه."""
    def __init__(self, slot: str, cost: int, trigger: str, shortcut=None):
        super().__init__()
        self.slot, self.shortcut, self.has_trigger = slot, shortcut, bool(trigger)
        self.title = f"{'تعديل رد' if shortcut else 'إضافة رد'} — {fmt_cost(cost)}"[:45]
        if not trigger:
            self.t_trigger = discord.ui.TextInput(label="الكلمة اللي يكتبونها (مثل: صباح)", max_length=25)
            self.add_item(self.t_trigger)
        self.t_reply = discord.ui.TextInput(label="رد البوت (يدعم {user} {name} {server})",
                                            style=discord.TextStyle.paragraph, max_length=500,
                                            default=shortcut["trigger_reply"] if shortcut else None)
        self.add_item(self.t_reply)

    async def on_submit(self, interaction: discord.Interaction):
        ok, msg = await apply_reply(interaction.guild, interaction.user, self.slot, self.t_reply.value,
                                    trigger=None if self.has_trigger else self.t_trigger.value,
                                    shortcut_id=self.shortcut["id"] if self.shortcut else None)
        if not ok:
            return await reply(interaction, msg, ephemeral=True)
        await show_shortcuts(interaction, self.slot, note=msg)


def _short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1] + "…"


async def show_shortcuts(interaction: discord.Interaction, slot: str, note: Optional[str] = None):
    guild, uid = interaction.guild, interaction.user.id
    asset = await db.get_asset(guild.id, uid, slot)
    if not asset:
        return await edit_reply(interaction, content="❌ ما عاد عندك هذي الرتبة.", embed=None, view=None)
    items = await db.get_asset_shortcuts(asset["id"])
    limit = shortcut_limit(asset["kind"])
    cost = 0 if asset["edits_used"] == 0 else EDIT_COST
    trigger = asset["trigger_text"] or ""

    lines = [f"**{n}.** {_short(r['trigger_reply'], 70)}" for n, r in enumerate(items, 1)]
    emb = discord.Embed(title=f"⚡ اختصار {KIND_AR[asset['kind']]}", color=discord.Color.blurple(),
                        description=(note + "\n\n" if note else "") +
                                    (f"**الكلمة:** `{trigger.replace(chr(96), chr(39))}`\n\n" if trigger else "ما حددت كلمة بعد.\n\n") +
                                    ("\n".join(lines) if lines else "ما عندك ردود بعد. اضغط **إضافة رد** 👇"))
    emb.add_field(name="📊 الردود", value=f"**{len(items)}/{limit}**", inline=True)
    emb.add_field(name="💰 تكلفة الإضافة/التعديل القادم", value=fmt_cost(cost), inline=True)
    emb.set_footer(text="البوت يختار رد عشوائي • الحذف مجاني • الاختصار يرد على أصحاب الرتبة بس")

    view = _PanelBase(uid, slot)

    async def fresh(i: discord.Interaction):
        a = await db.get_asset(i.guild_id, i.user.id, slot)
        if not a:
            await reply(i, "❌ ما عاد عندك هذي الرتبة.", ephemeral=True)
        return a

    async def add_cb(i: discord.Interaction):
        a = await fresh(i)
        if a:
            await i.response.send_modal(ReplyModal(slot, 0 if a["edits_used"] == 0 else EDIT_COST, a["trigger_text"] or ""))

    async def word_cb(i: discord.Interaction):
        a = await fresh(i)
        if a:
            await i.response.send_modal(TriggerModal(slot, a["trigger_text"] or "", 0 if a["edits_used"] == 0 else EDIT_COST))

    async def back(i: discord.Interaction):
        await show_role_panel(i, slot)

    view.add_btn("إضافة رد", add_cb, discord.ButtonStyle.success, row=0, emoji="➕", disabled=(len(items) >= limit))
    if trigger:
        view.add_btn("تغيير الكلمة", word_cb, discord.ButtonStyle.primary, row=0, emoji="🔤")
    view.add_btn("رجوع", back, discord.ButtonStyle.secondary, row=0, emoji="⬅️")

    if items:
        def make_opts():
            return [discord.SelectOption(label=f"رد {n}", value=str(r["id"]), description=_short(r["trigger_reply"], 100))
                    for n, r in enumerate(items[:25], 1)]

        edit_sel = discord.ui.Select(placeholder="✏️ اختر رد لتعديله", options=make_opts(), row=1)

        async def on_edit(i: discord.Interaction):
            a = await fresh(i)
            sc = await db.get_asset_shortcut(i.guild_id, a["id"], int(edit_sel.values[0])) if a else None
            if not sc:
                return await show_shortcuts(i, slot, note="❌ هذا الرد ما عاد موجود.")
            await i.response.send_modal(ReplyModal(slot, 0 if a["edits_used"] == 0 else EDIT_COST,
                                                   a["trigger_text"] or "", sc))

        edit_sel.callback = on_edit
        view.add_item(edit_sel)

        del_sel = discord.ui.Select(placeholder="🗑️ اختر رد لحذفه (مجاني)", options=make_opts(), row=2)

        async def on_delete(i: discord.Interaction):
            a = await fresh(i)
            sc = await db.get_asset_shortcut(i.guild_id, a["id"], int(del_sel.values[0])) if a else None
            if not sc:
                return await show_shortcuts(i, slot, note="❌ هذا الرد ما عاد موجود.")
            await db.delete_asset_shortcut(i.guild_id, a["id"], sc["id"])
            await show_shortcuts(i, slot, note="🗑️ تم حذف الرد (مجاني).")

        del_sel.callback = on_delete
        view.add_item(del_sel)

    await edit_reply(interaction, content=None, embed=emb, view=view)


async def show_role_panel(interaction: discord.Interaction, slot: str, note: Optional[str] = None):
    guild, member = interaction.guild, interaction.user
    asset = await db.get_asset(guild.id, member.id, slot)
    if not asset:
        return await edit_reply(interaction, content="❌ ما عاد عندك هذي الرتبة.", embed=None, view=None)
    role = guild.get_role(asset["role_id"])
    if not role:
        return await edit_reply(interaction, content="❌ الرتبة انحذفت من السيرفر.", embed=None, view=None)
    owned = [k for k in ("private", "family", "clan") if k != slot and await db.get_asset(guild.id, member.id, k)]
    cost = 0 if asset["edits_used"] == 0 else EDIT_COST

    emb = discord.Embed(title=f"{KIND_EMOJI[asset['kind']]} لوحة تحكم {KIND_AR[asset['kind']]}",
                        color=role.color if role.color.value else discord.Color.blurple())
    if note:
        emb.description = note
    emb.add_field(name="🏷️ الاسم", value=f"**{role.name}**\n{role.mention}", inline=True)
    scs = await db.get_asset_shortcuts(asset["id"])
    sc = f"ردود: **{len(scs)}/{shortcut_limit(asset['kind'])}**"
    if asset["trigger_text"]:
        sc = f"`{asset['trigger_text'].replace(chr(96), chr(39))}`\n" + sc
    emb.add_field(name="⚡ الاختصار", value=sc, inline=True)
    emb.add_field(name="💰 تكلفة التعديل القادم", value=fmt_cost(cost), inline=True)
    if slot != "private":
        deputies = await db.get_asset_deputies(asset["id"])
        members = await db.get_asset_members(guild.id, asset["id"])
        emb.add_field(name="👥 الأعضاء", value=f"**{len(members)}**", inline=True)
        emb.add_field(name=f"🎖️ النواب ({len(deputies)}/{MAX_DEPUTIES})",
                      value=" ".join(f"<@{d}>" for d in deputies) or "—", inline=True)
    emb.add_field(name="📖 تلميح", value="✏️ الاسم • 🎨 المظهر (لون وأيقونة) • ⚡ الاختصار يرد على أصحاب الرتبة بس • 🎖️ النواب يدعون معك.\n"
                                        "اضغط **تعليمات** للشرح الكامل.", inline=False)

    view = _PanelBase(member.id, slot)

    async def edit_name(i: discord.Interaction):
        await i.response.send_modal(NameModal(slot, role.name, cost))

    async def open_shortcuts(i: discord.Interaction):
        await show_shortcuts(i, slot)

    async def open_deputies(i: discord.Interaction):
        await show_deputies(i, slot)

    async def open_help(i: discord.Interaction):
        await show_help(i, slot)

    async def open_look(i: discord.Interaction):
        await show_appearance(i, slot)

    async def open_order(i: discord.Interaction):
        await show_order(i, slot, back_slot=slot)

    def switcher(target):
        async def switch(i: discord.Interaction):
            await show_role_panel(i, target)
        return switch

    view.add_btn("تعديل الاسم", edit_name, discord.ButtonStyle.primary, row=0, emoji="✏️")
    view.add_btn("الاختصار", open_shortcuts, discord.ButtonStyle.primary, row=0, emoji="⚡")
    view.add_btn("النواب", open_deputies, discord.ButtonStyle.success, row=0, emoji="🎖️", disabled=(slot == "private"))
    view.add_btn("المظهر", open_look, discord.ButtonStyle.primary, row=0, emoji="🎨")
    view.add_btn("تعليمات", open_help, discord.ButtonStyle.secondary, row=1, emoji="📖")
    if owned:
        view.add_btn("ترتيب رتبي", open_order, discord.ButtonStyle.secondary, row=1, emoji="↕️")
    for k in owned:
        view.add_btn(f"لوحة {KIND_AR[k]}", switcher(k), discord.ButtonStyle.secondary, row=1, emoji=KIND_EMOJI[k])
    await edit_reply(interaction, content=None, embed=emb, view=view)


# ═══════════════════════════ مظهر الرتبة وترتيبها ═══════════════════════════
PRESET_COLORS = {"أحمر": 0xE74C3C, "برتقالي": 0xE67E22, "أصفر": 0xF1C40F, "أخضر": 0x2ECC71, "تركوازي": 0x1ABC9C,
                 "أزرق": 0x3498DB, "بنفسجي": 0x9B59B6, "وردي": 0xFF69B4, "ذهبي": 0xD4AF37, "فضي": 0xBDC3C7,
                 "أبيض": 0xFFFFFE, "أسود": 0x010101}
HOLO = (11127295, 16759788, 16761760)   # ألوان الهولوغرافي في ديسكورد


def parse_hex(text: str) -> Optional[int]:
    t = text.strip().lstrip("#")
    if len(t) != 6:
        return None
    try:
        value = int(t, 16)
    except ValueError:
        return None
    return value or 1   # 0 = بدون لون


def role_features(guild: discord.Guild) -> dict:
    return {"icons": "ROLE_ICONS" in guild.features, "gradient": "ENHANCED_ROLE_COLORS" in guild.features}


async def _patch_colors(client, guild, role, primary: int, secondary=None, tertiary=None):
    from discord.http import Route
    body = {"colors": {"primary_color": primary, "secondary_color": secondary, "tertiary_color": tertiary}}
    await client.http.request(Route("PATCH", "/guilds/{guild_id}/roles/{role_id}", guild_id=guild.id, role_id=role.id),
                              json=body, reason="تعديل مظهر رتبة المتجر")


async def apply_style(interaction: discord.Interaction, slot: str, kind: str, value=None):
    """يغير مظهر الرتبة (لون، تدرج، هولوغرافي، أيقونة). أول تعديل مجاني. يرجع (نجح؟, رسالة)."""
    guild, member = interaction.guild, interaction.user
    gid, uid = guild.id, member.id
    asset = await db.get_asset(gid, uid, slot)
    role = guild.get_role(asset["role_id"]) if asset else None
    if not role:
        return False, "❌ ما عاد عندك هذي الرتبة."
    feat = role_features(guild)
    if kind in ("gradient", "holo") and not feat["gradient"]:
        return False, "❌ السيرفر ما يدعم التدرج والهولوغرافي (يحتاج بوست)."
    if kind in ("icon_emoji", "icon_image") and not feat["icons"]:
        return False, "❌ السيرفر ما يدعم أيقونات الرتب (يحتاج بوست)."
    free = kind == "icon_clear"
    cost = 0 if free else await _charge_edit(gid, uid, asset)
    if cost is None:
        return False, f"❌ التعديل يكلف **{money(EDIT_COST)}** ورصيدك ما يكفي."
    try:
        client = interaction.client
        if kind == "color":
            if feat["gradient"]:
                await _patch_colors(client, guild, role, value)
            else:
                await role.edit(color=discord.Color(value), reason="تعديل لون رتبة المتجر")
        elif kind == "gradient":
            await _patch_colors(client, guild, role, value[0], value[1])
        elif kind == "holo":
            await _patch_colors(client, guild, role, *HOLO)
        elif kind in ("icon_emoji", "icon_image"):
            await role.edit(display_icon=value, reason="أيقونة رتبة المتجر")
        elif kind == "icon_clear":
            await role.edit(display_icon=None, reason="إزالة أيقونة رتبة المتجر")
        if not free:
            await db.bump_asset_edit(gid, asset["id"])
    except discord.HTTPException as e:
        if cost:
            await _refund(gid, uid, cost)
        return False, f"❌ ديسكورد رفض التعديل{' وتم استرجاع فلوسك' if cost else ''}: `{getattr(e, 'text', e)}`"
    db.note(gid, "🎨 مظهر رتبة المتجر", f"العضو <@{uid}> عدّل مظهر {KIND_AR[asset['kind']]} ({kind})", uid)
    return True, ("✅ تم الحذف (مجاني)." if free else _edit_done_msg(cost, "تم تعديل المظهر"))


class HexModal(_PanelModal, title="لون مخصص"):
    def __init__(self, slot: str, gradient: bool, cost: int):
        super().__init__()
        self.slot, self.gradient = slot, gradient
        self.title = f"{'تدرج لونين' if gradient else 'لون مخصص'} — {fmt_cost(cost)}"[:45]
        self.c1 = discord.ui.TextInput(label="اللون (HEX مثل #ff8800)", max_length=7, min_length=6)
        self.add_item(self.c1)
        if gradient:
            self.c2 = discord.ui.TextInput(label="اللون الثاني (HEX)", max_length=7, min_length=6)
            self.add_item(self.c2)

    async def on_submit(self, interaction: discord.Interaction):
        first = parse_hex(self.c1.value)
        second = parse_hex(self.c2.value) if self.gradient else None
        if first is None or (self.gradient and second is None):
            return await reply(interaction, "❌ اللون لازم HEX من 6 خانات مثل `ff8800`.", ephemeral=True)
        ok, msg = await apply_style(interaction, self.slot, "gradient" if self.gradient else "color",
                                    (first, second) if self.gradient else first)
        if not ok:
            return await reply(interaction, msg, ephemeral=True)
        await show_appearance(interaction, self.slot, note=msg)


class EmojiModal(_PanelModal, title="إيموجي للرتبة"):
    def __init__(self, slot: str, cost: int):
        super().__init__()
        self.slot = slot
        self.title = f"أيقونة إيموجي — {fmt_cost(cost)}"[:45]
        self.emoji = discord.ui.TextInput(label="إيموجي عادي (مو مخصص)", max_length=8)
        self.add_item(self.emoji)

    async def on_submit(self, interaction: discord.Interaction):
        value = self.emoji.value.strip()
        if not value or value.isascii():
            return await reply(interaction, "❌ اكتب إيموجي عادي مثل 🔥 (الإيموجيات المخصصة ما تنفع).", ephemeral=True)
        ok, msg = await apply_style(interaction, self.slot, "icon_emoji", value)
        if not ok:
            return await reply(interaction, msg, ephemeral=True)
        await show_appearance(interaction, self.slot, note=msg)


async def show_appearance(interaction: discord.Interaction, slot: str, note: Optional[str] = None):
    guild, member = interaction.guild, interaction.user
    asset = await db.get_asset(guild.id, member.id, slot)
    role = guild.get_role(asset["role_id"]) if asset else None
    if not role:
        return await edit_reply(interaction, content="❌ ما عاد عندك هذي الرتبة.", embed=None, view=None)
    feat = role_features(guild)
    cost = 0 if asset["edits_used"] == 0 else EDIT_COST
    tick = lambda ok, text: f"{'✅' if ok else '🔒'} {text}" + ("" if ok else " — يحتاج السيرفر بوست")
    emb = discord.Embed(title=f"🎨 مظهر {KIND_AR[asset['kind']]}", color=role.color if role.color.value else discord.Color.blurple(),
                        description=(note + "\n\n" if note else "") + f"الرتبة: {role.mention}\nاللون الحالي: `#{role.color.value:06x}`")
    emb.add_field(name="المتاح في هذا السيرفر", inline=False, value="\n".join([
        "✅ لون عادي",
        tick(feat["gradient"], "تدرج لونين وهولوغرافي"),
        tick(feat["icons"], "أيقونة للرتبة (إيموجي أو صورة)")]))
    emb.add_field(name="💰 تكلفة التعديل القادم", value=fmt_cost(cost), inline=True)
    emb.set_footer(text="تغيير اللون أو الأيقونة يحسب تعديل مثل الاسم • إزالة الأيقونة مجانية")

    view = _PanelBase(member.id, slot)
    presets = discord.ui.Select(placeholder="🎨 اختر لون جاهز", row=0, options=[
        discord.SelectOption(label=n, value=str(v)) for n, v in PRESET_COLORS.items()])

    async def on_preset(i: discord.Interaction):
        ok, msg = await apply_style(i, slot, "color", int(presets.values[0]))
        await show_appearance(i, slot, note=msg)

    presets.callback = on_preset
    view.add_item(presets)

    async def custom(i):
        await i.response.send_modal(HexModal(slot, False, cost))

    async def gradient(i):
        await i.response.send_modal(HexModal(slot, True, cost))

    async def holo(i):
        ok, msg = await apply_style(i, slot, "holo")
        await show_appearance(i, slot, note=msg)

    async def icon_emoji(i):
        await i.response.send_modal(EmojiModal(slot, cost))

    async def icon_image(i):
        if not i.response.is_done():
            await i.response.defer()
        await i.followup.send("🖼️ ارسل الصورة هنا في الشات (مرفق، أقل من 256KB). عندك دقيقة.", ephemeral=True)
        try:
            msg = await i.client.wait_for("message", timeout=60, check=lambda m: (
                m.author.id == i.user.id and m.channel.id == i.channel_id and m.attachments))
        except asyncio.TimeoutError:
            return await i.followup.send("⌛ انتهى الوقت.", ephemeral=True)
        att = msg.attachments[0]
        try:
            if not (att.content_type or "").startswith("image/") or att.size > 256 * 1024:
                return await i.followup.send("❌ لازم صورة أقل من 256KB.", ephemeral=True)
            data = await att.read()
        finally:
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
        ok, note2 = await apply_style(i, slot, "icon_image", data)
        await show_appearance(i, slot, note=note2)

    async def icon_clear(i):
        ok, msg = await apply_style(i, slot, "icon_clear")
        await show_appearance(i, slot, note=msg)

    async def back(i):
        await show_role_panel(i, slot)

    view.add_btn("لون مخصص", custom, discord.ButtonStyle.primary, row=1, emoji="🖌️")
    view.add_btn("تدرج لونين", gradient, discord.ButtonStyle.primary, row=1, emoji="🌈", disabled=not feat["gradient"])
    view.add_btn("هولوغرافي", holo, discord.ButtonStyle.primary, row=1, emoji="✨", disabled=not feat["gradient"])
    view.add_btn("أيقونة إيموجي", icon_emoji, discord.ButtonStyle.secondary, row=2, emoji="😀", disabled=not feat["icons"])
    view.add_btn("أيقونة صورة", icon_image, discord.ButtonStyle.secondary, row=2, emoji="🖼️", disabled=not feat["icons"])
    view.add_btn("إزالة الأيقونة", icon_clear, discord.ButtonStyle.danger, row=2, emoji="🗑️", disabled=not feat["icons"])
    view.add_btn("رجوع", back, discord.ButtonStyle.secondary, row=3, emoji="⬅️")
    await edit_reply(interaction, content=None, embed=emb, view=view)


async def show_order(interaction: discord.Interaction, slot: Optional[str] = None, note: Optional[str] = None,
                     back_slot: Optional[str] = None):
    """ترتيب الرتب المملوكة (رتبة خاصة / عائلة / كلان) بين بعضها."""
    guild, member = interaction.guild, interaction.user
    owned = []
    for k in ("private", "family", "clan"):
        a = await db.get_asset(guild.id, member.id, k)
        r = guild.get_role(a["role_id"]) if a else None
        if r:
            owned.append((k, r))
    owned.sort(key=lambda x: x[1].position, reverse=True)   # الأعلى أول
    view = _PanelBase(member.id, back_slot or "private")
    if len(owned) < 2:
        return await edit_reply(interaction, content="❌ لازم تملك رتبتين على الأقل عشان ترتبهم.", embed=None, view=None)
    slot = slot if slot in dict(owned) else owned[0][0]
    idx = [k for k, _ in owned].index(slot)
    emb = discord.Embed(title="↕️ ترتيب رتبي", color=discord.Color.blurple(), description=(
        (note + "\n\n" if note else "") + "الأعلى يظهر فوق الباقي في السيرفر (ولونه هو اللي يتغلّب).\n\n"
        + "\n".join(f"**{n}.** {KIND_EMOJI[k]} {r.mention}{'  ◀️' if k == slot else ''}" for n, (k, r) in enumerate(owned, 1))))
    sel = discord.ui.Select(placeholder="اختر الرتبة اللي تبي تحركها", row=0, options=[
        discord.SelectOption(label=f"{KIND_AR[k]} — {r.name}"[:100], value=k, emoji=KIND_EMOJI[k], default=(k == slot))
        for k, r in owned])

    async def picked(i):
        await show_order(i, sel.values[0], back_slot=back_slot)

    async def move(i, step):
        fresh = [(k, guild.get_role(r.id)) for k, r in owned]
        a, b = fresh[idx], fresh[idx + step]
        top = guild.me.top_role
        if not a[1] or not b[1] or a[1] >= top or b[1] >= top:
            return await show_order(i, slot, note="❌ رتبة البوت لازم تكون أعلى من رتبك.", back_slot=back_slot)
        try:
            await guild.edit_role_positions({a[1]: b[1].position, b[1]: a[1].position}, reason="ترتيب رتب المتجر")
        except discord.HTTPException as e:
            return await show_order(i, slot, note=f"❌ ما قدرت أحركها: `{getattr(e, 'text', e)}`", back_slot=back_slot)
        await show_order(i, slot, note="✅ تم التحريك.", back_slot=back_slot)

    async def up(i):
        await move(i, -1)

    async def down(i):
        await move(i, 1)

    async def back(i):
        await show_role_panel(i, back_slot or slot)

    sel.callback = picked
    view.add_item(sel)
    view.add_btn("فوق", up, discord.ButtonStyle.primary, row=1, emoji="⬆️", disabled=(idx == 0))
    view.add_btn("تحت", down, discord.ButtonStyle.primary, row=1, emoji="⬇️", disabled=(idx == len(owned) - 1))
    view.add_btn("رجوع", back, discord.ButtonStyle.secondary, row=1, emoji="⬅️")
    await edit_reply(interaction, content=None, embed=emb, view=view)


async def show_help(interaction: discord.Interaction, slot: str):
    emb = discord.Embed(title="📖 تعليمات لوحة التحكم", description=HELP_TEXT, color=discord.Color.blurple())
    view = _PanelBase(interaction.user.id, slot)

    async def back(i: discord.Interaction):
        await show_role_panel(i, slot)

    view.add_btn("رجوع", back, discord.ButtonStyle.secondary, row=0, emoji="⬅️")
    await edit_reply(interaction, content=None, embed=emb, view=view)


async def show_deputies(interaction: discord.Interaction, slot: str, note: Optional[str] = None):
    guild, uid = interaction.guild, interaction.user.id
    asset = await db.get_asset(guild.id, uid, slot)
    if not asset:
        return await edit_reply(interaction, content="❌ ما عندك عائلة/كلان.", embed=None, view=None)
    deputies = await db.get_asset_deputies(asset["id"])

    emb = discord.Embed(title="🎖️ إدارة النواب", color=discord.Color.gold(),
                        description=(note + "\n\n" if note else "") +
                        f"عيّن حتى **{MAX_DEPUTIES}** نواب يساعدونك في دعوة الأعضاء.\n"
                        "• النائب لازم يكون **عضو** في عائلتك/كلانك (ادعه بـ `/role` أول)\n"
                        "• يقدر يدعو أعضاء، وإذا انحظرت الدعوات ينحظر معك\n"
                                        "• التعيين والإزالة **مجانية**")
    emb.add_field(name=f"النواب الحاليين ({len(deputies)}/{MAX_DEPUTIES})",
                  value=" ".join(f"<@{d}>" for d in deputies) or "—", inline=False)

    view = _PanelBase(uid, slot)

    add_sel = discord.ui.UserSelect(placeholder="➕ اختر عضو لتعيينه نائب", min_values=1, max_values=1, row=0)

    async def on_add(i: discord.Interaction):
        m = add_sel.values[0]
        a = await db.get_asset(i.guild_id, i.user.id, slot)
        if not a:
            return await reply(i, "❌ ما عندك عائلة/كلان.", ephemeral=True)
        if m.bot or m.id == i.user.id:
            return await reply(i, "❌ اختر عضو ثاني (مو بوت ولا نفسك).", ephemeral=True)
        ms = await db.get_membership(a["id"], m.id)
        if not ms:
            return await reply(i, "❌ لازم يكون عضو في عائلتك/كلانك أول (ادعه بـ `/role`).", ephemeral=True)
        if ms["deputy"]:
            return await reply(i, "❌ هو نائب بالفعل.", ephemeral=True)
        if len(await db.get_asset_deputies(a["id"])) >= MAX_DEPUTIES:
            return await reply(i, f"❌ الحد الأقصى **{MAX_DEPUTIES}** نواب، أزل نائب أول.", ephemeral=True)
        await db.set_deputy(a["id"], m.id, True)
        await show_deputies(i, slot, note=f"🎖️ تم تعيين {m.mention} نائباً.")

    add_sel.callback = on_add
    view.add_item(add_sel)

    if deputies:
        opts = []
        for d in deputies:
            mem = guild.get_member(d)
            opts.append(discord.SelectOption(label=(mem.display_name if mem else str(d))[:100], value=str(d)))
        rem_sel = discord.ui.Select(placeholder="➖ اختر نائب لإزالته", options=opts, row=1)

        async def on_remove(i: discord.Interaction):
            target = int(rem_sel.values[0])
            a = await db.get_asset(i.guild_id, i.user.id, slot)
            if not a:
                return await reply(i, "❌ ما عندك عائلة/كلان.", ephemeral=True)
            await db.set_deputy(a["id"], target, False)
            await show_deputies(i, slot, note=f"➖ تمت إزالة <@{target}> من النيابة.")

        rem_sel.callback = on_remove
        view.add_item(rem_sel)

    async def back(i: discord.Interaction):
        await show_role_panel(i, slot)

    view.add_btn("رجوع", back, discord.ButtonStyle.secondary, row=2, emoji="⬅️")
    await edit_reply(interaction, content=None, embed=emb, view=view)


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
        await reply(interaction, "❌ أنت في أكثر من عائلة/كلان، حدد وحدة من القائمة.", ephemeral=True)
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
        self._join_times = {}      # (guild, user) -> آخر طلب انضمام

    # ───────────── متجر الرتب (من /store) ─────────────
    async def open_shop(self, interaction: discord.Interaction):
        eco = await db.get_economy_data(interaction.guild_id, interaction.user.id)
        emb = discord.Embed(title="🛒 متجر السيرفر", color=discord.Color.gold(),
                            description=f"رصيدك: **{money(eco['credits'])}**\nتقدر تملك الثلاثة بنفس الوقت (وحدة من كل نوع) 👇")
        emb.add_field(name=f"{KIND_EMOJI['private']} رتبة خاصة — {money(PRICES['private'])}",
                      value=f"رتبة باسمك لك وحدك، واختصار بـ **{SHORTCUT_LIMITS['private']}** ردود.", inline=False)
        emb.add_field(name=f"{KIND_EMOJI['family']} عائلة — {money(PRICES['family'])}",
                      value=f"تدعو لها أعضاء وتعيّن نائبين، واختصار بـ **{SHORTCUT_LIMITS['family']}** ردود.", inline=False)
        emb.add_field(name=f"{KIND_EMOJI['clan']} كلان — {money(PRICES['clan'])}",
                      value=f"كلان مستقل: تدعو له أعضاء، وتنضم له العائلات بموافقتك، واختصار بـ **{SHORTCUT_LIMITS['clan']}** ردود.",
                      inline=False)
        emb.set_footer(text=f"تعديل الرتبة بـ /role: أول مرة مجاناً، بعدها {EDIT_COST:,} كل تعديل")
        await reply(interaction, embed=emb, view=ShopView(), ephemeral=True)

    # ───────────── /role (قائمة الرتب والعوائل والكلانات) ─────────────
    @app_commands.command(name="role", description="رتبتك الخاصة وعائلتك وكلانك: تحكم، دعوة، طرد، خروج")
    @app_commands.guild_only()
    async def role(self, interaction: discord.Interaction):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        guild, uid = interaction.guild, interaction.user.id
        priv = await db.get_asset(guild.id, uid, "private")
        fam = await db.get_asset(guild.id, uid, "family")
        clan = await db.get_asset(guild.id, uid, "clan")
        owned_groups = [a for a in (fam, clan) if a]
        invitable = await db.get_invite_groups(guild.id, uid)
        member_of = await db.get_member_groups(guild.id, uid)
        deputy_of = await db.get_member_groups(guild.id, uid, deputy_only=True)

        def names(rows):
            return "، ".join(f"<@&{r['role_id']}>" for r in rows if r) or "—"

        emb = discord.Embed(title="🎭 الرتب والعوائل والكلانات", color=discord.Color.blurple(), description=(
            f"**رتبتك الخاصة:** {names([priv])}\n"
            f"**عائلتك:** {names([fam])}\n"
            f"**كلانك:** {names([clan])}\n"
            f"**عضو في:** {names(member_of)}\n"
            f"**نائب في:** {names(deputy_of)}"))
        if not (priv or owned_groups):
            emb.set_footer(text="تقدر تشتري رتبة أو عائلة أو كلان من /store")
        view = discord.ui.View(timeout=300)

        def button(label, emoji, callback, style=discord.ButtonStyle.secondary, row=0):
            b = discord.ui.Button(label=label, emoji=emoji, style=style, row=row)
            b.callback = callback
            view.add_item(b)

        def panel(slot):
            async def go(i):
                await show_role_panel(i, slot)
            return go

        if priv:
            button("رتبتي الخاصة", KIND_EMOJI["private"], panel("private"), discord.ButtonStyle.primary)
        if fam:
            button("لوحة عائلتي", KIND_EMOJI["family"], panel("family"), discord.ButtonStyle.primary)
        if clan:
            button("لوحة كلاني", KIND_EMOJI["clan"], panel("clan"), discord.ButtonStyle.primary)
        if len([a for a in (priv, fam, clan) if a]) >= 2:
            async def order(i):
                await show_order(i)
            button("ترتيب رتبي", "↕️", order, row=0)
        if invitable:
            button("دعوة عضو", "📨", lambda i: self.pick_then_member(i, invitable, self.do_invite),
                   discord.ButtonStyle.success, row=1)
        if owned_groups:
            button("طرد عضو", "👢", lambda i: self.pick_then_member(i, owned_groups, self.do_kick),
                   discord.ButtonStyle.danger, row=1)
        if fam:
            button("ضم عائلتي لكلان", "🏠", lambda i: self.ask_clan(i, True), discord.ButtonStyle.success, row=2)
        button("انضمام لكلان", "⚔️", lambda i: self.ask_clan(i, False), discord.ButtonStyle.success, row=2)
        if member_of:
            button("خروج", "🚪", lambda i: self.pick_group_menu(i, member_of, self.do_leave), discord.ButtonStyle.danger, row=3)
        if deputy_of:
            button("ترك النيابة", "🙋", lambda i: self.pick_group_menu(i, deputy_of, self.do_resign), row=3)
        await reply(interaction, embed=emb, view=view, ephemeral=True)

    async def ask_clan(self, interaction: discord.Interaction, as_family: bool):
        sel = discord.ui.RoleSelect(placeholder="اختر رتبة الكلان")

        async def chosen(i):
            await self.request_join(i, sel.values[0], as_family)

        sel.callback = chosen
        view = discord.ui.View(timeout=180)
        view.add_item(sel)
        await reply(interaction, "اختر رتبة الكلان اللي تبي تنضم له:" if not as_family
                    else "اختر رتبة الكلان اللي تبي تنضم له **عائلتك كاملة**:", view=view, ephemeral=True)

    async def request_join(self, interaction: discord.Interaction, role: discord.Role, as_family: bool):
        gid, uid, now = interaction.guild_id, interaction.user.id, time.time()
        clan = await db.get_asset_by_role(gid, role.id)
        if not clan or clan["kind"] != "clan":
            return await reply(interaction, "❌ هذي الرتبة مو كلان.", ephemeral=True)
        owner = interaction.guild.get_member(clan["owner_id"])
        if not owner:
            return await reply(interaction, "❌ صاحب الكلان مو في السيرفر.", ephemeral=True)
        fam = None
        if as_family:
            fam = await db.get_asset(gid, uid, "family")
            if not fam:
                return await reply(interaction, "❌ ما عندك عائلة.", ephemeral=True)
        if uid == clan["owner_id"]:
            return await reply(interaction, "❌ أنت صاحب هذا الكلان.", ephemeral=True)
        if not as_family and await db.get_membership(clan["id"], uid):
            return await reply(interaction, "❌ أنت بالفعل عضو في هذا الكلان.", ephemeral=True)
        if as_family:
            people = [fam["owner_id"]] + await db.get_asset_members(gid, fam["id"])
            fresh = [p for p in dict.fromkeys(people) if p != clan["owner_id"] and not await db.get_membership(clan["id"], p)]
            if not fresh:
                return await reply(interaction, "❌ كل أعضاء عائلتك بالفعل في هذا الكلان.", ephemeral=True)
        if now - self._join_times.get((gid, uid), 0) < JOIN_COOLDOWN:
            return await reply(interaction, "⏳ انتظر شوي قبل طلب ثاني.", ephemeral=True)
        if (clan["id"], uid) in self._pending:
            return await reply(interaction, "⏳ طلبك لهذا الكلان معلق بالفعل.", ephemeral=True)
        self._join_times[(gid, uid)] = now

        view = JoinRequestView(clan["id"], owner.id, interaction.user, fam["id"] if fam else None)
        self._pending.add((clan["id"], uid))
        what = (f"عائلة {interaction.user.mention} (**{len(fresh)}** عضو)" if fam else interaction.user.mention)
        emb = discord.Embed(color=discord.Color.green(), title=f"{KIND_EMOJI['clan']} طلب انضمام إلى {role.name}",
                            description=f"{what} يطلب الانضمام إلى {role.mention}\n"
                                        f"{owner.mention} عندك **5 دقائق** للقبول أو الرفض.")
        await reply(interaction, content=owner.mention, embed=emb, view=view,
                    allowed_mentions=discord.AllowedMentions(users=[owner]))
        view.interaction = interaction
        await view.wait()
        self._pending.discard((clan["id"], uid))

    async def pick_group_menu(self, interaction, rows, action):
        """يختار العائلة/الكلان (لو أكثر من وحدة) ثم ينفذ."""
        if len(rows) == 1:
            return await action(interaction, str(rows[0]["id"]))
        sel = discord.ui.Select(placeholder="اختر العائلة/الكلان", options=[
            discord.SelectOption(label=getattr(interaction.guild.get_role(r["role_id"]), "name", str(r["id"]))[:100],
                                 value=str(r["id"])) for r in rows[:25]])

        async def chosen(i):
            await action(i, sel.values[0])

        sel.callback = chosen
        view = discord.ui.View(timeout=180)
        view.add_item(sel)
        await reply(interaction, "اختر العائلة/الكلان:", view=view, ephemeral=True)

    async def pick_then_member(self, interaction, rows, action):
        async def with_group(i, group_id):
            sel = discord.ui.UserSelect(placeholder="اختر العضو")

            async def chosen(it):
                member = it.guild.get_member(sel.values[0].id)
                if not member:
                    return await reply(it, "❌ العضو مو في السيرفر.", ephemeral=True)
                await action(it, member, group_id)

            sel.callback = chosen
            view = discord.ui.View(timeout=180)
            view.add_item(sel)
            await reply(i, "اختر العضو:", view=view, ephemeral=True)

        await self.pick_group_menu(interaction, rows, with_group)

    # ───────────── /invite ─────────────
    async def do_invite(self, interaction: discord.Interaction, member: discord.Member, group: Optional[str] = None):
        gid, uid = interaction.guild_id, interaction.user.id
        now = time.time()

        rows = await db.get_invite_groups(gid, uid)
        asset = await pick_group(interaction, rows, group,
                                 "❌ ما عندك صلاحية دعوة: لازم تكون مالك عائلة/كلان أو نائب. اشترِ عائلة من `/store`.")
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


    # ───────────── /leave و /resign و /kick_member ─────────────
    async def do_leave(self, interaction: discord.Interaction, group: Optional[str] = None):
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


    async def do_resign(self, interaction: discord.Interaction, group: Optional[str] = None):
        gid = interaction.guild_id
        rows = await db.get_member_groups(gid, interaction.user.id, deputy_only=True)
        asset = await pick_group(interaction, rows, group, "❌ أنت مو نائب في أي عائلة/كلان.")
        if not asset:
            return
        await db.set_deputy(asset["id"], interaction.user.id, False)
        await reply(interaction, "✅ تخليت عن النيابة.", ephemeral=True)


    async def do_kick(self, interaction: discord.Interaction, member: discord.Member, group: Optional[str] = None):
        gid = interaction.guild_id
        asset = await db.get_asset_by_id(gid, int(group)) if group and group.isdigit() else None
        if not asset or asset["owner_id"] != interaction.user.id or asset["kind"] == "private":
            return await reply(interaction, "❌ الطرد لمالك العائلة/الكلان فقط.", ephemeral=True)
        if not await db.get_membership(asset["id"], member.id):
            return await reply(interaction, "❌ هذا العضو مو في عائلتك/كلانك.", ephemeral=True)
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
        replies, _, role_id = hit
        reply_text = random.choice(replies)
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
