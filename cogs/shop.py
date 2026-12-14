"""
متجر السيرفر: رتبة خاصة / عائلة / كلان.

القواعد:
  • كل شخص يملك رتبة خاصة وحدة وعائلة وحدة فقط (والكلان ترقية للعائلة: لازم تشتري العائلة أول).
  • العضو يقدر ينضم لأكثر من عائلة/كلان.
  • /role  : لوحة تحكم (اسم الرتبة، الاختصارات، النواب، تعليمات). أول تعديل مجاني، بعدها 10k.
  • عدد الاختصارات: رتبة خاصة 5 • عائلة 10 • كلان 15 (إضافة/تعديل اختصار = تعديل، والحذف مجاني).
  • الاختصارات تشتغل بس لأصحاب الرتبة (مالك الرتبة الخاصة / أعضاء العائلة أو الكلان).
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
SHORTCUT_LIMITS = {"private": 5, "family": 10, "clan": 15}   # أقصى عدد اختصارات لكل نوع رتبة
KIND_AR = {"private": "رتبة خاصة", "family": "عائلة", "clan": "كلان"}
KIND_EMOJI = {"private": "💎", "family": "🏠", "clan": "⚔️"}

INVITE_LIMIT = 3            # عدد الدعوات
INVITE_WINDOW = 60          # خلال كم ثانية
INVITE_BAN_SECONDS = 600    # مدة الحظر (10 دقائق)
INVITE_EXPIRE = 300         # الدعوة تنتهي بعد 5 دقائق
TRIGGER_COOLDOWN = 5        # ثواني بين كل رد اختصار بنفس القناة

NO_PINGS = discord.AllowedMentions.none()


def shortcut_limit(kind: str) -> int:
    return SHORTCUT_LIMITS.get(kind, 1)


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
            return "❌ أنت نائب في عائلة/كلان، لازم تتخلى عن النيابة أول (`/role`) عشان تقدر ترقّي عائلتك لكلان."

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
        db.note(gid, "🛒 ترقية إلى كلان (المتجر)", f"العضو <@{uid}> رقّى عائلته{f' {role.mention}' if role else ''} (-{money(price)})", uid)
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

    db.note(gid, f"🛒 شراء {KIND_AR[kind]} (المتجر)", f"العضو <@{uid}> اشترى {role.mention} بـ {money(price)}", uid)
    extra = "\nعدّل اسمها بـ `/role` (أول تعديل مجاني)."
    if kind != "private":
        extra += "\nادعُ أعضاء بـ `/role`، وعيّن نوابك من `/role`، وترقّها لكلان من `/store`."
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


# ═══════════════════════════ لوحة تحكم /role ═══════════════════════════
def fmt_cost(cost: int) -> str:
    return "مجاني 🎁" if cost == 0 else money(cost)


HELP_TEXT = (
    "**✏️ تعديل الاسم**\n"
    "يغيّر اسم الرتبة في السيرفر (من 1 إلى 32 حرف).\n\n"
    "**⚡ الاختصارات**\n"
    "تضيف **كلمة** ومعها **رد**، ولما أي شخص **يملك الرتبة** يكتب الكلمة في الشات، البوت يرد عليه بالرد. "
    "غير أصحاب الرتبة ما يرد عليهم.\n"
    "• **مثال:** الكلمة: `صباح` ← الرد: `صباح النور {user} ☀️`\n"
    "   إذا كتب صاحب الرتبة «صباح» يرد البوت: «صباح النور @منشنه ☀️»\n"
    f"• عدد الاختصارات: رتبة خاصة **{SHORTCUT_LIMITS['private']}** • عائلة **{SHORTCUT_LIMITS['family']}** • "
    f"كلان **{SHORTCUT_LIMITS['clan']}**\n"
    "• تقدر تستخدم في الرد: `{user}` منشن الكاتب • `{name}` اسمه • `{server}` اسم السيرفر\n"
    "• الاختصار ما يتكرر عند شخص ثاني، ولا يبدأ بـ `Z.` أو `/`\n"
    "• من زر **الاختصارات** تضيف اختصار جديد، أو تختار واحد من القائمة تعدله أو تحذفه\n\n"
    f"**💰 التكلفة**\n"
    f"أول تعديل مجاني، وكل تعديل بعده **{EDIT_COST:,}**. تغيير الاسم أو إضافة/تعديل اختصار يحسب تعديل. "
    "حذف الاختصار وإدارة النواب **مجانية** وما تحسب.\n\n"
    "**🎖️ النواب** *(عائلة/كلان فقط)*\n"
    f"• حد أقصى **{MAX_DEPUTIES}** نواب، ولازم يكونون أعضاء أول (ادعهم بـ `/role`)\n"
    "• النائب يقدر يدعو أعضاء بـ `/role`\n"
    "• إذا العائلة/الكلان انحظرت دعوات (سبام) ينحظر النواب معها\n"
    "• النائب ما يقدر يرقّي عائلته لكلان إلا إذا تخلى عن النيابة بـ `/role`\n"
    "• لو طلعت من السيرفر، نوابك يكملون يدعون للعائلة\n\n"
    "**📨 الأعضاء**\n"
    "الدعوة بـ `/role`، والطرد بـ `/role` (للمالك فقط)، والعضو يطلع بنفسه بـ `/role`.\n\n"
    "**⚔️ الكلان**\n"
    "ترقية للعائلة من `/store` (لازم تشتري العائلة أول)."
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


async def apply_shortcut(guild: discord.Guild, member: discord.Member, slot: str,
                         trigger: str, reply_text: str, shortcut_id: Optional[int] = None):
    """إضافة اختصار جديد (shortcut_id=None) أو تعديل اختصار موجود. يحسب تعديل (أول مرة مجاني). يرجع (نجح؟, رسالة)."""
    gid, uid = guild.id, member.id
    asset = await db.get_asset(gid, uid, slot)
    if not asset:
        return False, "❌ ما عاد عندك هذي الرتبة."

    trigger, reply_text = trigger.strip(), reply_text.strip()
    if not (1 <= len(trigger) <= 25):
        return False, "❌ الاختصار من 1 إلى 25 حرف."
    if trigger.lower().startswith(("z.", "zc.", "/")):
        return False, "❌ هذا الاختصار محجوز لأوامر البوت."
    if not (1 <= len(reply_text) <= 500):
        return False, "❌ الرد من 1 إلى 500 حرف."

    limit = shortcut_limit(asset["kind"])
    existing = await db.find_shortcut_by_trigger(gid, trigger)
    if existing and existing["id"] != shortcut_id:
        if existing["asset_id"] == asset["id"]:
            return False, "❌ عندك اختصار بنفس الكلمة بالفعل."
        return False, "❌ هذا الاختصار مستخدم عند شخص ثاني."

    if shortcut_id is None:
        if len(await db.get_asset_shortcuts(asset["id"])) >= limit:
            return False, f"❌ وصلت الحد الأقصى **{limit}** اختصارات. احذف اختصار أول."
    else:
        cur = await db.get_asset_shortcut(gid, asset["id"], shortcut_id)
        if not cur:
            return False, "❌ هذا الاختصار انحذف."
        if cur["trigger_text"] == trigger and cur["trigger_reply"] == reply_text:
            return True, "ℹ️ ما تغيّر شي، وما انخصم عليك شي."

    cost = await _charge_edit(gid, uid, asset)
    if cost is None:
        return False, f"❌ التعديل يكلف **{money(EDIT_COST)}** ورصيدك ما يكفي."
    try:
        if shortcut_id is None:
            st = await db.add_asset_shortcut(gid, asset["id"], trigger, reply_text, limit)
        else:
            st = await db.update_asset_shortcut(gid, asset["id"], shortcut_id, trigger, reply_text)
        if st != "ok":
            if cost:
                await _refund(gid, uid, cost)
            return False, {"limit": f"❌ وصلت الحد الأقصى **{limit}** اختصارات.",
                           "dup": "❌ هذا الاختصار مستخدم عند شخص ثاني.",
                           "missing": "❌ هذا الاختصار انحذف."}.get(st, "❌ فشل الحفظ.")
        await db.bump_asset_edit(gid, asset["id"])
    except Exception as e:
        if cost:
            await _refund(gid, uid, cost)
        return False, f"❌ فشل التعديل{' وتم استرجاع فلوسك' if cost else ''}.\n`{e}`"
    db.note(gid, "⚡ اختصار رتبة المتجر", f"العضو <@{uid}> {'أضاف' if shortcut_id is None else 'عدّل'} اختصار `{trigger}` ({KIND_AR[asset['kind']]})", uid)
    return True, _edit_done_msg(cost, "تمت إضافة الاختصار" if shortcut_id is None else "تم تعديل الاختصار")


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


class ShortcutModal(_PanelModal, title="اختصار"):
    """إضافة اختصار جديد (shortcut=None) أو تعديل اختصار موجود."""
    def __init__(self, slot: str, cost: int, shortcut=None):
        super().__init__()
        self.slot, self.shortcut = slot, shortcut
        self.title = f"{'تعديل اختصار' if shortcut else 'إضافة اختصار'} — {fmt_cost(cost)}"[:45]
        self.t_trigger = discord.ui.TextInput(label="الكلمة اللي يكتبونها (مثل: صباح)", max_length=25,
                                              default=shortcut["trigger_text"] if shortcut else None)
        self.t_reply = discord.ui.TextInput(label="رد البوت (يدعم {user} {name} {server})",
                                            style=discord.TextStyle.paragraph, max_length=500,
                                            default=shortcut["trigger_reply"] if shortcut else None)
        self.add_item(self.t_trigger)
        self.add_item(self.t_reply)

    async def on_submit(self, interaction: discord.Interaction):
        ok, msg = await apply_shortcut(interaction.guild, interaction.user, self.slot,
                                       self.t_trigger.value, self.t_reply.value,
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

    lines = [f"**{n}.** `{r['trigger_text'].replace('`', chr(39))}` ← {_short(r['trigger_reply'], 60)}"
             for n, r in enumerate(items, 1)]
    emb = discord.Embed(title=f"⚡ اختصارات {KIND_AR[asset['kind']]}", color=discord.Color.blurple(),
                        description=(note + "\n\n" if note else "") +
                                    ("\n".join(lines) if lines else "ما عندك اختصارات بعد. اضغط **إضافة** 👇"))
    emb.add_field(name="📊 الاستخدام", value=f"**{len(items)}/{limit}**", inline=True)
    emb.add_field(name="💰 تكلفة الإضافة/التعديل القادم", value=fmt_cost(cost), inline=True)
    emb.set_footer(text="الحذف مجاني • الاختصار يرد على أصحاب الرتبة بس")

    view = _PanelBase(uid, slot)

    async def fresh_cost(i: discord.Interaction) -> Optional[int]:
        a = await db.get_asset(i.guild_id, i.user.id, slot)
        if not a:
            await reply(i, "❌ ما عاد عندك هذي الرتبة.", ephemeral=True)
            return None
        return 0 if a["edits_used"] == 0 else EDIT_COST

    async def add_cb(i: discord.Interaction):
        c = await fresh_cost(i)
        if c is None:
            return
        await i.response.send_modal(ShortcutModal(slot, c))

    async def back(i: discord.Interaction):
        await show_role_panel(i, slot)

    view.add_btn("إضافة", add_cb, discord.ButtonStyle.success, row=0, emoji="➕", disabled=(len(items) >= limit))
    view.add_btn("رجوع", back, discord.ButtonStyle.secondary, row=0, emoji="⬅️")

    if items:
        def make_opts():
            return [discord.SelectOption(label=_short(r["trigger_text"], 100), value=str(r["id"]),
                                         description=_short(r["trigger_reply"], 100)) for r in items]

        edit_sel = discord.ui.Select(placeholder="✏️ اختر اختصار لتعديله", options=make_opts(), row=1)

        async def on_edit(i: discord.Interaction):
            a = await db.get_asset(i.guild_id, i.user.id, slot)
            sc = await db.get_asset_shortcut(i.guild_id, a["id"], int(edit_sel.values[0])) if a else None
            if not sc:
                return await show_shortcuts(i, slot, note="❌ هذا الاختصار ما عاد موجود.")
            await i.response.send_modal(ShortcutModal(slot, 0 if a["edits_used"] == 0 else EDIT_COST, sc))

        edit_sel.callback = on_edit
        view.add_item(edit_sel)

        del_sel = discord.ui.Select(placeholder="🗑️ اختر اختصار لحذفه (مجاني)", options=make_opts(), row=2)

        async def on_delete(i: discord.Interaction):
            a = await db.get_asset(i.guild_id, i.user.id, slot)
            sc = await db.get_asset_shortcut(i.guild_id, a["id"], int(del_sel.values[0])) if a else None
            if not sc:
                return await show_shortcuts(i, slot, note="❌ هذا الاختصار ما عاد موجود.")
            await db.delete_asset_shortcut(i.guild_id, a["id"], sc["id"])
            await show_shortcuts(i, slot, note=f"🗑️ تم حذف الاختصار `{sc['trigger_text'].replace('`', chr(39))}` (مجاني).")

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
    other = await db.get_asset(guild.id, member.id, "group" if slot == "private" else "private")
    cost = 0 if asset["edits_used"] == 0 else EDIT_COST

    emb = discord.Embed(title=f"{KIND_EMOJI[asset['kind']]} لوحة تحكم {KIND_AR[asset['kind']]}",
                        color=role.color if role.color.value else discord.Color.blurple())
    if note:
        emb.description = note
    emb.add_field(name="🏷️ الاسم", value=f"**{role.name}**\n{role.mention}", inline=True)
    scs = await db.get_asset_shortcuts(asset["id"])
    sc = f"**{len(scs)}/{shortcut_limit(asset['kind'])}**"
    if scs:
        sc += "\n" + _short("، ".join(f"`{r['trigger_text'].replace(chr(96), chr(39))}`" for r in scs), 200)
    emb.add_field(name="⚡ الاختصارات", value=sc, inline=True)
    emb.add_field(name="💰 تكلفة التعديل القادم", value=fmt_cost(cost), inline=True)
    if slot == "group":
        deputies = await db.get_asset_deputies(asset["id"])
        members = await db.get_asset_members(guild.id, asset["id"])
        emb.add_field(name="👥 الأعضاء", value=f"**{len(members)}**", inline=True)
        emb.add_field(name=f"🎖️ النواب ({len(deputies)}/{MAX_DEPUTIES})",
                      value=" ".join(f"<@{d}>" for d in deputies) or "—", inline=True)
    emb.add_field(name="📖 تلميح", value="✏️ الاسم • ⚡ الاختصارات ترد على أصحاب الرتبة بس • 🎖️ النواب يدعون معك.\n"
                                        "اضغط **تعليمات** للشرح الكامل.", inline=False)

    view = _PanelBase(member.id, slot)

    async def edit_name(i: discord.Interaction):
        await i.response.send_modal(NameModal(slot, role.name, cost))

    async def open_shortcuts(i: discord.Interaction):
        await show_shortcuts(i, slot)

    async def open_deputies(i: discord.Interaction):
        await show_deputies(i)

    async def open_help(i: discord.Interaction):
        await show_help(i, slot)

    async def switch(i: discord.Interaction):
        await show_role_panel(i, "group" if slot == "private" else "private")

    view.add_btn("تعديل الاسم", edit_name, discord.ButtonStyle.primary, row=0, emoji="✏️")
    view.add_btn("الاختصارات", open_shortcuts, discord.ButtonStyle.primary, row=0, emoji="⚡")
    view.add_btn("النواب", open_deputies, discord.ButtonStyle.success, row=0, emoji="🎖️", disabled=(slot != "group"))
    view.add_btn("تعليمات", open_help, discord.ButtonStyle.secondary, row=1, emoji="📖")
    if other:
        view.add_btn("لوحة العائلة/الكلان" if slot == "private" else "لوحة الرتبة الخاصة", switch,
                     discord.ButtonStyle.secondary, row=1, emoji="🔀")
    await edit_reply(interaction, content=None, embed=emb, view=view)


async def show_help(interaction: discord.Interaction, slot: str):
    emb = discord.Embed(title="📖 تعليمات لوحة التحكم", description=HELP_TEXT, color=discord.Color.blurple())
    view = _PanelBase(interaction.user.id, slot)

    async def back(i: discord.Interaction):
        await show_role_panel(i, slot)

    view.add_btn("رجوع", back, discord.ButtonStyle.secondary, row=0, emoji="⬅️")
    await edit_reply(interaction, content=None, embed=emb, view=view)


async def show_deputies(interaction: discord.Interaction, note: Optional[str] = None):
    guild, uid = interaction.guild, interaction.user.id
    asset = await db.get_asset(guild.id, uid, "group")
    if not asset:
        return await edit_reply(interaction, content="❌ ما عندك عائلة/كلان.", embed=None, view=None)
    deputies = await db.get_asset_deputies(asset["id"])

    emb = discord.Embed(title="🎖️ إدارة النواب", color=discord.Color.gold(),
                        description=(note + "\n\n" if note else "") +
                        f"عيّن حتى **{MAX_DEPUTIES}** نواب يساعدونك في دعوة الأعضاء.\n"
                        "• النائب لازم يكون **عضو** في عائلتك/كلانك (ادعه بـ `/role` أول)\n"
                        "• يقدر يدعو أعضاء، وإذا انحظرت الدعوات ينحظر معك\n"
                        "• ما يقدر يرقّي عائلته لكلان إلا إذا تخلى عن النيابة\n"
                        "• التعيين والإزالة **مجانية**")
    emb.add_field(name=f"النواب الحاليين ({len(deputies)}/{MAX_DEPUTIES})",
                  value=" ".join(f"<@{d}>" for d in deputies) or "—", inline=False)

    view = _PanelBase(uid, "group")

    add_sel = discord.ui.UserSelect(placeholder="➕ اختر عضو لتعيينه نائب", min_values=1, max_values=1, row=0)

    async def on_add(i: discord.Interaction):
        m = add_sel.values[0]
        a = await db.get_asset(i.guild_id, i.user.id, "group")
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
        await show_deputies(i, note=f"🎖️ تم تعيين {m.mention} نائباً.")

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
            a = await db.get_asset(i.guild_id, i.user.id, "group")
            if not a:
                return await reply(i, "❌ ما عندك عائلة/كلان.", ephemeral=True)
            await db.set_deputy(a["id"], target, False)
            await show_deputies(i, note=f"➖ تمت إزالة <@{target}> من النيابة.")

        rem_sel.callback = on_remove
        view.add_item(rem_sel)

    async def back(i: discord.Interaction):
        await show_role_panel(i, "group")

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

    # ───────────── متجر الرتب (من /store) ─────────────
    async def open_shop(self, interaction: discord.Interaction):
        eco = await db.get_economy_data(interaction.guild_id, interaction.user.id)
        emb = discord.Embed(title="🛒 متجر السيرفر", color=discord.Color.gold(),
                            description=f"رصيدك: **{money(eco['credits'])}**\nاضغط على المنتج اللي تبيه 👇")
        emb.add_field(name=f"{KIND_EMOJI['private']} رتبة خاصة — {money(PRICES['private'])}",
                      value=f"رتبة باسمك لك وحدك مع **{SHORTCUT_LIMITS['private']}** اختصارات. (وحدة لكل شخص)", inline=False)
        emb.add_field(name=f"{KIND_EMOJI['family']} عائلة — {money(PRICES['family'])}",
                      value=f"رتبة عائلة تدعو لها أعضاء بـ `/role`، وتعيّن نائبين من `/role`، مع **{SHORTCUT_LIMITS['family']}** اختصارات. (وحدة لكل شخص)", inline=False)
        emb.add_field(name=f"{KIND_EMOJI['clan']} كلان — {money(PRICES['clan'])}",
                      value=f"ترقية لعائلتك (لازم تشتري العائلة أول) وترتفع اختصاراتك إلى **{SHORTCUT_LIMITS['clan']}**.", inline=False)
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
        grp = await db.get_asset(guild.id, uid, "group")
        invitable = await db.get_invite_groups(guild.id, uid)
        member_of = await db.get_member_groups(guild.id, uid)
        deputy_of = await db.get_member_groups(guild.id, uid, deputy_only=True)
        if not (priv or grp or invitable or member_of or deputy_of):
            return await reply(interaction, "❌ ما عندك رتبة خاصة ولا عائلة. اشتريها من `/store`.", ephemeral=True)

        def names(rows):
            return "، ".join(f"<@&{r['role_id']}>" for r in rows) or "—"

        emb = discord.Embed(title="🎭 الرتب والعوائل والكلانات", color=discord.Color.blurple(), description=(
            f"**رتبتك الخاصة:** {names([priv] if priv else [])}\n"
            f"**عائلتك/كلانك:** {names([grp] if grp else [])}\n"
            f"**عضو في:** {names(member_of)}\n"
            f"**نائب في:** {names(deputy_of)}"))
        view = discord.ui.View(timeout=300)

        def button(label, emoji, callback, style=discord.ButtonStyle.secondary):
            b = discord.ui.Button(label=label, emoji=emoji, style=style)
            b.callback = callback
            view.add_item(b)

        if priv:
            button("رتبتي الخاصة", "👑", lambda i: show_role_panel(i, "private"), discord.ButtonStyle.primary)
        if grp:
            button("إدارة عائلتي", "🏠", lambda i: show_role_panel(i, "group"), discord.ButtonStyle.primary)
        if invitable:
            button("دعوة عضو", "📨", lambda i: self.pick_then_member(i, invitable, self.do_invite),
                   discord.ButtonStyle.success)
        if grp:
            button("طرد عضو", "👢", lambda i: self.pick_then_member(i, [grp], self.do_kick), discord.ButtonStyle.danger)
        if member_of:
            button("خروج", "🚪", lambda i: self.pick_group_menu(i, member_of, self.do_leave), discord.ButtonStyle.danger)
        if deputy_of:
            button("ترك النيابة", "🙋", lambda i: self.pick_group_menu(i, deputy_of, self.do_resign))
        await reply(interaction, embed=emb, view=view, ephemeral=True)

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
        await reply(interaction, "✅ تخليت عن النيابة، وتقدر ترقّي عائلتك لكلان الحين إذا ما عندك نيابة ثانية.",
                    ephemeral=True)


    async def do_kick(self, interaction: discord.Interaction, member: discord.Member, group: Optional[str] = None):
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
