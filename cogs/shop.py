"""
متجر السيرفر: رتبة خاصة / عائلة / كلان.

القواعد:
  • كل شخص يملك رتبة خاصة وحدة وعائلة وحدة فقط (والكلان ترقية للعائلة: لازم تشتري العائلة أول).
  • العضو يقدر ينضم لأكثر من عائلة/كلان.
  • /role  : لوحة تحكم (اسم الرتبة، الاختصار، النواب، تعليمات). أول تعديل مجاني، بعدها 10k.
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


# ═══════════════════════════ لوحة تحكم /role ═══════════════════════════
def fmt_cost(cost: int) -> str:
    return "مجاني 🎁" if cost == 0 else money(cost)


HELP_TEXT = (
    "**✏️ تعديل الاسم**\n"
    "يغيّر اسم الرتبة في السيرفر (من 1 إلى 32 حرف).\n\n"
    "**⚡ الاختصار**\n"
    "تكتب كلمة (مثل: ويبو) ومعها رد. لما أي شخص **يملك الرتبة** يكتب الكلمة في الشات، البوت يرد عليه بالرد. "
    "غير أصحاب الرتبة ما يرد عليهم.\n"
    "• تقدر تستخدم في الرد: `{user}` منشن الكاتب • `{name}` اسمه • `{server}` اسم السيرفر\n"
    "• الاختصار ما يتكرر عند شخص ثاني، ولا يبدأ بـ `Z.` أو `/`\n"
    "• اترك الخانتين **فاضيتين** لحذف الاختصار (مجاني)\n\n"
    f"**💰 التكلفة**\n"
    f"أول تعديل مجاني، وكل تعديل بعده **{EDIT_COST:,}**. تغيير الاسم أو الاختصار يحسب تعديل. "
    "حذف الاختصار وإدارة النواب **مجانية** وما تحسب.\n\n"
    "**🎖️ النواب** *(عائلة/كلان فقط)*\n"
    f"• حد أقصى **{MAX_DEPUTIES}** نواب، ولازم يكونون أعضاء أول (ادعهم بـ `/invite`)\n"
    "• النائب يقدر يدعو أعضاء بـ `/invite`\n"
    "• إذا العائلة/الكلان انحظرت دعوات (سبام) ينحظر النواب معها\n"
    "• النائب ما يقدر يرقّي عائلته لكلان إلا إذا تخلى عن النيابة بـ `/resign`\n"
    "• لو طلعت من السيرفر، نوابك يكملون يدعون للعائلة\n\n"
    "**📨 الأعضاء**\n"
    "الدعوة بـ `/invite`، والطرد بـ `/kick_member` (للمالك فقط)، والعضو يطلع بنفسه بـ `/leave`.\n\n"
    "**⚔️ الكلان**\n"
    "ترقية للعائلة من `/shop` (لازم تشتري العائلة أول)."
)


async def apply_edit(guild: discord.Guild, member: discord.Member, slot: str,
                     name: Optional[str] = None, trigger: Optional[str] = None, reply_text: Optional[str] = None):
    """يتحقق، يخصم (أول تعديل مجاني)، ويطبق. يرجع (نجح؟, رسالة)."""
    gid, uid = guild.id, member.id
    asset = await db.get_asset(gid, uid, slot)
    if not asset:
        return False, "❌ ما عاد عندك هذي الرتبة."
    role = guild.get_role(asset["role_id"])
    if not role:
        return False, "❌ الرتبة انحذفت من السيرفر."

    new_name = new_trigger = new_reply = None
    if name is not None:
        name = name.strip()
        if not (1 <= len(name) <= 32):
            return False, "❌ اسم الرتبة من 1 إلى 32 حرف."
        if name != role.name:
            new_name = name
    if trigger is not None:
        trigger, reply_text = trigger.strip(), (reply_text or "").strip()
        if not (1 <= len(trigger) <= 25):
            return False, "❌ الاختصار من 1 إلى 25 حرف."
        if trigger.lower().startswith(("z.", "zc.", "/")):
            return False, "❌ هذا الاختصار محجوز لأوامر البوت."
        if not (1 <= len(reply_text) <= 500):
            return False, "❌ الرد من 1 إلى 500 حرف."
        owner_id = await db.trigger_owner(gid, trigger)
        if owner_id and owner_id != asset["id"]:
            return False, "❌ هذا الاختصار مستخدم عند شخص ثاني."
        if trigger != asset["trigger_text"]:
            new_trigger = trigger
        if reply_text != asset["trigger_reply"]:
            new_reply = reply_text

    if new_name is None and new_trigger is None and new_reply is None:
        return True, "ℹ️ ما تغيّر شي، وما انخصم عليك شي."

    cost = 0 if asset["edits_used"] == 0 else EDIT_COST
    if cost and not await db.spend_credits(gid, uid, cost):
        return False, f"❌ التعديل يكلف **{money(cost)}** ورصيدك ما يكفي."
    try:
        if new_name is not None:
            await role.edit(name=new_name, reason=f"تعديل من صاحب الرتبة ({member})")
        await db.update_asset_edit(gid, asset["id"], trigger=new_trigger, reply_text=new_reply)
    except Exception as e:
        if cost:
            await _refund(gid, uid, cost)
        return False, f"❌ فشل التعديل{' وتم استرجاع فلوسك' if cost else ''}.\n`{e}`"
    return True, f"✅ تم التحديث ({'مجاني 🎁' if cost == 0 else '-' + money(cost)}). التعديل القادم: **{fmt_cost(EDIT_COST)}**."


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


class ShortcutModal(_PanelModal, title="الاختصار"):
    def __init__(self, slot: str, asset, cost: int):
        super().__init__()
        self.slot, self.asset = slot, asset
        self.title = f"الاختصار — {fmt_cost(cost)}"[:45]
        self.t_trigger = discord.ui.TextInput(label="الكلمة اللي يكتبونها (مثل: ويبو)", required=False, max_length=25,
                                              default=asset["trigger_text"] or None)
        self.t_reply = discord.ui.TextInput(label="رد البوت (يدعم {user} {name} {server})", required=False,
                                            style=discord.TextStyle.paragraph, max_length=500,
                                            default=asset["trigger_reply"] or None)
        self.add_item(self.t_trigger)
        self.add_item(self.t_reply)

    async def on_submit(self, interaction: discord.Interaction):
        trig, rep = self.t_trigger.value.strip(), self.t_reply.value.strip()
        if not trig and not rep:   # حذف الاختصار (مجاني)
            if not self.asset["trigger_text"]:
                return await reply(interaction, "ℹ️ ما عندك اختصار عشان يتحذف.", ephemeral=True)
            await db.clear_asset_shortcut(interaction.guild_id, self.asset["id"])
            return await show_role_panel(interaction, self.slot, note="🗑️ تم حذف الاختصار (مجاني).")
        if not trig or not rep:
            return await reply(interaction, "❌ لازم تكتب **الكلمة** و**الرد** مع بعض (أو اتركهم فاضيين للحذف).",
                               ephemeral=True)
        ok, msg = await apply_edit(interaction.guild, interaction.user, self.slot, trigger=trig, reply_text=rep)
        if not ok:
            return await reply(interaction, msg, ephemeral=True)
        await show_role_panel(interaction, self.slot, note=msg)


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
    sc = f"`{asset['trigger_text']}`\n{asset['trigger_reply'][:120]}" if asset["trigger_text"] else "—"
    emb.add_field(name="⚡ الاختصار", value=sc, inline=True)
    emb.add_field(name="💰 تكلفة التعديل القادم", value=fmt_cost(cost), inline=True)
    if slot == "group":
        deputies = await db.get_asset_deputies(asset["id"])
        members = await db.get_asset_members(guild.id, asset["id"])
        emb.add_field(name="👥 الأعضاء", value=f"**{len(members)}**", inline=True)
        emb.add_field(name=f"🎖️ النواب ({len(deputies)}/{MAX_DEPUTIES})",
                      value=" ".join(f"<@{d}>" for d in deputies) or "—", inline=True)
    emb.add_field(name="📖 تلميح", value="✏️ الاسم • ⚡ الاختصار يرد على أصحاب الرتبة بس • 🎖️ النواب يدعون معك.\n"
                                        "اضغط **تعليمات** للشرح الكامل.", inline=False)

    view = _PanelBase(member.id, slot)

    async def edit_name(i: discord.Interaction):
        await i.response.send_modal(NameModal(slot, role.name, cost))

    async def edit_shortcut(i: discord.Interaction):
        fresh = await db.get_asset(i.guild_id, i.user.id, slot)
        await i.response.send_modal(ShortcutModal(slot, fresh or asset, cost))

    async def open_deputies(i: discord.Interaction):
        await show_deputies(i)

    async def open_help(i: discord.Interaction):
        await show_help(i, slot)

    async def switch(i: discord.Interaction):
        await show_role_panel(i, "group" if slot == "private" else "private")

    view.add_btn("تعديل الاسم", edit_name, discord.ButtonStyle.primary, row=0, emoji="✏️")
    view.add_btn("الاختصار", edit_shortcut, discord.ButtonStyle.primary, row=0, emoji="⚡")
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
                        "• النائب لازم يكون **عضو** في عائلتك/كلانك (ادعه بـ `/invite` أول)\n"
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
            return await reply(i, "❌ لازم يكون عضو في عائلتك/كلانك أول (ادعه بـ `/invite`).", ephemeral=True)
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

    # ───────────── /role (لوحة تحكم) ─────────────
    @app_commands.command(name="role", description="لوحة تحكم رتبتك الخاصة / عائلتك / كلانك")
    @app_commands.guild_only()
    async def role(self, interaction: discord.Interaction):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        gid, uid = interaction.guild_id, interaction.user.id
        priv = await db.get_asset(gid, uid, "private")
        grp = await db.get_asset(gid, uid, "group")
        if not priv and not grp:
            return await reply(interaction, "❌ ما عندك رتبة خاصة ولا عائلة. اشتريها من `/shop`.", ephemeral=True)
        await show_role_panel(interaction, "private" if priv else "group")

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
