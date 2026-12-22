import os
import json
import time
import asyncio
from telethon import TelegramClient, events, Button
from telethon.sessions import StringSession, MemorySession
from telethon.errors import MessageNotModifiedError, SessionPasswordNeededError
from dotenv import load_dotenv, set_key

from database_manager import (
    get_user_data, save_user_data, get_all_users, get_tenants, save_tenants, get_feature_toggles, save_feature_toggles,
    get_profile_view, get_profile_name, save_profile_data, update_profile_fields,
    create_profile_2, rename_profile, set_profile_paused, delete_profile_2,
    is_vip_user, is_profiles_feature_unlocked, has_profile_2, has_active_multi_profiles, build_profiles_summary,
    find_source_conflict_profile, normalize_profile_id,
)

ENV_FILE = '.env'
TENANTS_FILE = 'tenants.json'

load_dotenv(ENV_FILE, override=True)
API_ID = int(os.getenv('API_ID', '0'))
API_HASH = os.getenv('API_HASH', '')
BOT_TOKEN = os.getenv('BOT_TOKEN', '')

bot = TelegramClient(MemorySession(), API_ID, API_HASH)

user_states = {}
login_sessions = {}  # Temporary storage for OTP login clients
active_profiles = {}  # chat_id -> "1" or "2"
pending_profile_action = {}  # chat_id -> ("feat", key) | ("menu", None)


def _has_multi_profiles(chat_id, root_data=None):
    toggles = get_feature_toggles() or {}
    return has_active_multi_profiles(chat_id, root_data, toggles=toggles)


def _get_selected_profile_id(chat_id, root_data=None):
    root = root_data if isinstance(root_data, dict) else get_user_data(chat_id)
    if not _has_multi_profiles(chat_id, root):
        return "1"
    pid = active_profiles.get(chat_id)
    return pid if pid in ("1", "2") else None


def _eff_profile_id(chat_id, root_data=None):
    return _get_selected_profile_id(chat_id, root_data) or "1"


def _get_prof(chat_id, root_data=None):
    root = root_data if isinstance(root_data, dict) else get_user_data(chat_id)
    return get_profile_view(root, _eff_profile_id(chat_id, root))


def _save_prof(chat_id, prof_data):
    pid = _eff_profile_id(chat_id)
    return save_profile_data(chat_id, pid, prof_data)


def _build_profile_picker_panel(chat_id, root_data=None):
    root = root_data if isinstance(root_data, dict) else get_user_data(chat_id)
    toggles = get_feature_toggles() or {}
    summary = build_profiles_summary(chat_id, root, toggles=toggles)
    lines = ["🗂️ **Select a Profile**", "", "Choose which profile you want to manage before continuing."]
    buttons = []
    for p in summary["profiles"]:
        status_txt = " ⏸️" if p.get("paused") else ""
        label = f"👤 {p['name']}{status_txt} ({p['sources_count']}S / {p['targets_count']}T)"
        buttons.append([Button.inline(label, f"select_profile:{p['id']}".encode("utf-8"))])
    buttons.append([Button.inline("⚙️ Manage Profiles", b"menu_profiles")])
    return "\n".join(lines), buttons


def _build_profiles_menu(chat_id, root_data=None):
    root = root_data if isinstance(root_data, dict) else get_user_data(chat_id)
    toggles = get_feature_toggles() or {}
    if not is_profiles_feature_unlocked(chat_id, toggles=toggles):
        msg = (
            "🗂️ **Multi-Profile Forwarding**\n\n"
            "🔒 This feature is currently locked by the Administrator.\n\n"
            "Profile 1 continues forwarding normally."
        )
        buttons = [[Button.inline("🔙 Back", b"back")]]
        return msg, buttons

    summary = build_profiles_summary(chat_id, root, toggles=toggles)
    if not summary["is_vip"]:
        msg = (
            "🗂️ **Profiles (VIP 💎)**\n\n"
            "Multi-Profile forwarding is available for **VIP (Lifetime PRO)** members only.\n\n"
            "💬 Message Admin @apklord55 to upgrade to VIP."
        )
        if summary["profile_2_tier_paused"]:
            msg += "\n\n⏸️ Your second profile is paused and safely saved. It will resume automatically once VIP access is restored."
        buttons = [
            [Button.url("💎 Message Admin for VIP", "https://t.me/apklord55")],
            [Button.inline("🔙 Back", b"back")],
        ]
        return msg, buttons

    lines = [
        "🗂️ **Profiles [VIP 💎]**",
        "",
        "Run up to 2 separate forwarding profiles on one account. Each profile keeps its own sources, targets, links, word swaps, media, sleep mode, and drip queue.",
        "📝 Profile names use plain text only (no emojis).",
        "",
    ]
    buttons = []
    for p in summary["profiles"]:
        state_lbl = "⏸️ Paused" if p.get("paused") else "🟢 Active"
        lines.append(f"• **{p['name']}** [{state_lbl}] — 📌 {p['sources_count']} Sources | 🎯 {p['targets_count']} Targets")
    active_pid = _eff_profile_id(chat_id, root)
    lines.append("")
    lines.append(f"📍 Currently selected: **{get_profile_name(root, active_pid)}**")

    if not summary["has_profile_2"]:
        buttons.append([Button.inline("➕ Create Profile 2", b"profile_create")])
        buttons.append([Button.inline("✏️ Rename Profile 1", b"profile_rename:1")])
    else:
        p2 = summary["profiles"][1]
        buttons.append([
            Button.inline(f"👤 Open {summary['profiles'][0]['name']}", b"select_profile:1"),
            Button.inline(f"👤 Open {p2['name']}", b"select_profile:2"),
        ])
        buttons.append([
            Button.inline("✏️ Rename Profile 1", b"profile_rename:1"),
            Button.inline("✏️ Rename Profile 2", b"profile_rename:2"),
        ])
        pause_lbl = "▶️ Resume Profile 2" if p2.get("manual_paused") else "⏸️ Pause Profile 2"
        pause_cb = b"profile_resume:2" if p2.get("manual_paused") else b"profile_pause:2"
        buttons.append([
            Button.inline(pause_lbl, pause_cb),
            Button.inline("🗑️ Delete Profile 2", b"profile_delete_confirm:2"),
        ])
    buttons.append([Button.inline("🔙 Back", b"back")])
    return "\n".join(lines), buttons



def is_admin(chat_id):
    load_dotenv(ENV_FILE, override=True)
    admin_id = os.getenv('ADMIN_ID', '').strip()
    return str(chat_id) == admin_id

def is_pro(chat_id):
    if is_admin(chat_id): return True
    return get_user_data(chat_id).get("is_pro", False)

def is_tenant(chat_id):
    if is_admin(chat_id):
        return True
    return str(chat_id) in get_tenants()

def get_main_keyboard(chat_id):
    root_data = get_user_data(chat_id)
    pid = _eff_profile_id(chat_id, root_data)
    user_data = get_profile_view(root_data, pid)
    sources = user_data.get('sources', [])
    targets = user_data.get('targets', [])
    
    # Check if they have an active session string configured
    has_session = bool(root_data.get('session_string', ''))
    status_text = "🟢 Connected" if has_session else "🔴 Disconnected"
    
    buttons = [
        [Button.inline(f"📱 Account: {status_text}", b"status")],
    ]
    
    if not has_session:
        buttons.append([Button.inline("🔑 Connect Account", b"connect_account")])
        buttons.append([Button.inline("🛠️ Manual Session Login", b"manual_session")])
        buttons.append([Button.inline("💬 24/7 Support", b"menu_support"), Button.inline("ℹ️ About Us", b"menu_about")])
    else:
        if _has_multi_profiles(chat_id, root_data):
            pname = get_profile_name(root_data, pid)
            buttons.append([Button.inline(f"🗂️ Profile: {pname} (🔄 Switch)", b"switch_profile"), Button.inline("⚙️ Manage Profiles", b"menu_profiles")])
        else:
            buttons.append([Button.inline("🗂️ Profiles [VIP]", b"menu_profiles")])
        buttons.extend([
            [Button.inline(f"📌 Sources ({len(sources)})", b"menu_sources"), Button.inline(f"🎯 Targets ({len(targets)})", b"menu_targets")],
            [Button.inline("✨ Modification Rules", b"menu_modifications"), Button.inline("🚀 Auto-Posting Suite [PRO 💎]", b"menu_autoposting")],
            [Button.inline("🗑️ Deletion Suite", b"menu_deletion"), Button.inline("📖 How to Use", b"menu_instructions")],
            [Button.inline("⚙️ Settings [PRO 💎]", b"menu_settings"), Button.inline("🔌 Disconnect", b"disconnect_account")],
            [Button.inline("💬 Support", b"menu_support"), Button.inline("ℹ️ About Us", b"menu_about")],
            [Button.inline("💡 Suggest a Feature", b"suggest_feature")]
        ])
    
    try:
        from channel_engine import OFFICIAL_CHANNEL_URL
        if not root_data.get("official_channel_joined", False):
            buttons.append([Button.url("Join Official Channel", OFFICIAL_CHANNEL_URL)])
    except Exception:
        pass

    if is_admin(chat_id):
        buttons.append([Button.inline("👑 Admin Panel", b"admin_panel")])
        
    return buttons


async def send_promo_broadcast_message(target_chat_id, message, buttons=None, image_path=None, image_url=None):
    """Send a broadcast item (optional image + HTML text + bot inline button) safely via Telethon."""
    media = None
    if image_path and os.path.exists(image_path):
        media = image_path
    elif image_url and str(image_url).startswith(("http://", "https://")):
        media = str(image_url).strip()

    try:
        if media and len(message or "") <= 1024:
            await bot.send_file(int(target_chat_id), media, caption=message, buttons=buttons, parse_mode='html')
            return True
        if media:
            await bot.send_file(int(target_chat_id), media)
        await bot.send_message(int(target_chat_id), message, buttons=buttons, parse_mode='html')
        return True
    except Exception:
        try:
            if media and len(message or "") <= 1024:
                await bot.send_file(int(target_chat_id), media, caption=message, buttons=buttons)
                return True
            if media:
                await bot.send_file(int(target_chat_id), media)
            await bot.send_message(int(target_chat_id), message, buttons=buttons)
            return True
        except Exception:
            return False
    
async def wait_for_qr_login_task(chat_id, tmp_client, qr_login, msg, api_id, api_hash):
    try:
        await qr_login.wait(120)
    except asyncio.TimeoutError:
        await bot.send_message(chat_id, "❌ QR Code expired. Please try connecting again.")
        await tmp_client.disconnect()
        return
    except SessionPasswordNeededError:
        user_states[chat_id] = {"step": "waiting_for_password"}
        login_sessions[chat_id] = {
            "client": tmp_client,
            "api_id": api_id,
            "api_hash": api_hash,
            "msg_id": msg.id
        }
        await bot.send_message(chat_id, "🔒 **Two-Step Verification Enabled**\n\nPlease enter your Telegram password to complete the QR login:")
        return
    except Exception as e:
        await bot.send_message(chat_id, f"❌ Failed to login via QR: {e}")
        await tmp_client.disconnect()
        return

    # Success
    user_data = get_user_data(chat_id)
    user_data["session_string"] = tmp_client.session.save()
    user_data["api_id"] = api_id
    user_data["api_hash"] = api_hash
    save_user_data(chat_id, user_data)
    user_states[chat_id] = None
    
    await bot.send_message(chat_id, "✅ **Account Successfully Connected via QR Code!**", buttons=get_main_keyboard(chat_id))
    try:
        await bot.delete_messages(chat_id, msg.id)
    except Exception as e:
        pass
    await tmp_client.disconnect()
def _format_links_menu_text(user_data):
    """Build plain-English Links & Branding prompt shared by Bot menu and shortcuts."""
    current_link = user_data.get("replace_all_links_with", "")
    current_user = user_data.get("replace_all_usernames_with", "")
    current_exclude = user_data.get("exclude_link_keywords", "")
    rules = user_data.get("link_rules", []) or []
    rules_txt = "\n".join(
        f"  • If old link has `{r.get('match')}` ➡️ `{r.get('replace') or 'Keep untouched'}`"
        for r in rules if isinstance(r, dict) and r.get("match")
    ) or "  *(None yet)*"
    return (
        f"**🔗 Links & @Usernames**\n\n"
        f"**Specific Link Rules ({len(rules)}):**\n{rules_txt}\n\n"
        f"**Default Link(s) for Other Links:**\n`{current_link or '(empty - only Specific Link Rules apply)'}`\n"
        f"**Never Touch Links Containing:** `{current_exclude or '(none)'}`\n"
        f"**Swap All @Usernames To:** `{current_user or '(empty)'}`\n\n"
        f"💡 **How to swap 2 DIFFERENT links in one post (Simple Examples):**\n"
        f"Suppose a post has two links: a **Register** link and a **Telegram** link.\n"
        f"• **Option 1 — Set a rule for each link (Easiest):**\n"
        f"  Reply: `RULE=site1.com -> https://your-link-1.com`\n"
        f"  Then: `RULE=site2.com -> https://your-link-2.com`\n"
        f"  *(Want one of them left alone? Reply `RULE=site2.com -> KEEP`)*\n"
        f"• **Option 2 — Swap 1st & 2nd link by order:**\n"
        f"  Reply: `LINK=https://your-link-1.com | https://your-link-2.com`\n"
        f"  *(Or paste 1 link for all links: `LINK=https://yoursite.com`)*\n\n"
        f"**Other Quick Commands (reply with any):**\n"
        f"• `DELRULE=site1.com` *(remove 1 rule)* or `CLEARRULES` *(remove all rules)*\n"
        f"• `LINK=CLEAR` *(stop using Default Link — only Specific Rules apply)*\n"
        f"• `EXCLUDE=redbagCode, gift` *(or `CLEAR EXCLUDE`)*\n"
        f"• `USER=@yourchannel` *(swaps every @username to yours)*"
    )


def _format_signals_menu(user_data):
    """Build Mines Signal Multi-Image Pool text and inline buttons."""
    imgs = user_data.get("signal_images") or []
    enabled = bool(user_data.get("signal_image_enabled", False))
    mode = str(user_data.get("signal_image_mode") or "random").strip().lower()
    keywords = str(user_data.get("signal_image_keywords") or "").strip()

    status_txt = "🟢 ACTIVE (Auto-replaces Mines signal images)" if (enabled and imgs) else ("⏸ PAUSED (Images uploaded)" if enabled else "🔴 OFF")
    mode_txt = "In Order (1 → 2 → 3)" if mode == "sequence" else "Smart Shuffle (No back-to-back repeat)"
    preview_lines = "\n".join(
        f"  {idx+1}. `{item.get('name') or item.get('url') or item.get('id')}`"
        for idx, item in enumerate(imgs[:8]) if isinstance(item, dict)
    ) or "  *(No images uploaded yet)*"
    if len(imgs) > 8:
        preview_lines += f"\n  *...and {len(imgs) - 8} more*"

    text = (
        f"**🎰 Mines Signal Multi-Image Pool ({len(imgs)} / 30)**\n\n"
        f"**Status:** {status_txt}\n"
        f"**Pick Mode:** `{mode_txt}`\n"
        f"**Extra Keywords:** `{keywords or '(auto Mines detector active)'}`\n\n"
        f"**Uploaded Images:**\n{preview_lines}\n\n"
        f"💡 **How to add images (Send Multiple!):**\n"
        f"• **Send 1 photo or select multiple photos together** in chat right now — each photo is saved cleanly!\n"
        f"• Or paste image links (one per line).\n"
        f"• **Quick commands:** `ON`, `OFF`, `MODE=random`, `MODE=sequence`, `KEYWORDS=word1, word2`, `CLEAR KEYWORDS`, `CLEAR`, or `DONE`."
    )
    toggle_lbl = "🔴 Turn OFF" if enabled else "🟢 Turn ON"
    mode_btn_lbl = "🔀 Mode: Shuffle" if mode != "sequence" else "🔢 Mode: In Order"
    buttons = [
        [Button.inline(toggle_lbl, b"toggle_signals"), Button.inline(mode_btn_lbl, b"toggle_signal_mode")],
        [Button.inline("🗑 Clear All Images", b"clear_signal_images")],
        [Button.inline("✅ Done / Back", b"back_modifications")],
    ]
    return text, buttons


def _format_payment_menu(user_data):
    """Build Account Strip & Replace menu text + buttons."""
    enabled = bool(user_data.get("strip_payment_details", False))
    mode = str(user_data.get("payment_details_mode") or "strip").strip().lower()
    rep_text = str(user_data.get("payment_replacement_text") or "").strip()

    if not enabled:
        status_line = "🔴 OFF (Accounts left untouched)"
    elif mode == "replace" and rep_text:
        status_line = "🔄 REPLACE (Swapping competitor accounts with yours)"
    else:
        status_line = "🧹 SMART STRIP (Deleting competitor accounts & wallets)"

    rep_preview = rep_text if rep_text else "(none saved yet)"
    text = (
        f"**💵 Account Details (Smart Strip & Replace)**\n\n"
        f"**Current Mode:** {status_line}\n\n"
        f"**Your Replacement Account Text:**\n`{rep_preview}`\n\n"
        f"💡 **How it works:**\n"
        f"Automatically catches whole multi-line bank blocks (Bank, Account Number, Name, Opay/Kuda/Access/IBAN, etc.) AND crypto wallets (BTC, ETH, USDT TRC20, TON) — while leaving normal text like *create an account* untouched.\n\n"
        f"👉 **To REPLACE accounts with yours:** just reply right now with your bank/wallet details (multi-line works!), or use the buttons below."
    )
    buttons = [
        [Button.inline("🧹 Smart Strip (Remove)", b"payment_mode_strip"), Button.inline("🔄 Use Replace Mode", b"payment_mode_replace")],
        [Button.inline("🔴 Turn OFF", b"payment_mode_off"), Button.inline("🗑 Clear Saved Text", b"payment_clear_rep")],
        [Button.inline("🔙 Back to Settings", b"menu_settings")],
    ]
    return text, buttons


def _get_instructions_menu():
    """Return shared top-level How To Use text and 6 topic buttons."""
    text = (
        "📖 **How To Use WP Relay (Simple Step-by-Step Guide)**\n\n"
        "You don't need any tech skills! Everything works right here in this Bot AND in the Mini App.\n\n"
        "Tap any step below for plain-English instructions and ready-to-copy examples:"
    )
    buttons = [
        [Button.inline("📲 1. Connect Your Telegram Account", b"inst_connect")],
        [Button.inline("🎯 2. Pick Channels to Copy & Post", b"inst_channels")],
        [Button.inline("🔗 3. Swap 1 or 2 Links, Words & Photos", b"inst_modify")],
        [Button.inline("🚀 4. Space Out Posts & Night Pause", b"inst_auto")],
        [Button.inline("🗑️ 5. Auto-Delete & Security PIN", b"inst_deletion")],
        [Button.inline("⚙️ 6. Safety Switches & Quick Commands", b"inst_advanced")],
        [Button.inline("🔙 Back to Main Menu", b"back")]
    ]
    return text, buttons


_ADMIN_FEATURE_TOGGLE_DEFS = [
    ("drip_posting_unlocked", "Drip Posting", False, "toggle_admin_drip"),
    ("ai_watermark_unlocked", "AI Watermark", False, "toggle_admin_ai"),
    ("sleep_mode_unlocked", "Sleep Mode", False, "toggle_admin_sleep"),
    ("deletion_unlocked", "Deletion Suite", False, "toggle_admin_del"),
    ("cta_buttons_unlocked", "CTA Buttons", True, "toggle_admin_cta"),
    ("video_swap_unlocked", "Video Swapper", True, "toggle_admin_video"),
    ("image_swap_unlocked", "Photo Override", True, "toggle_admin_image"),
    ("signal_images_unlocked", "Mines Signals", True, "toggle_admin_signals"),
    ("payment_strip_unlocked", "Account Replace", True, "toggle_admin_payment"),
    ("link_rules_unlocked", "Links & Rules", True, "toggle_admin_links"),
    ("word_swap_unlocked", "Word Swapper", True, "toggle_admin_words"),
    ("smart_delay_unlocked", "Smart Delay", True, "toggle_admin_delay"),
    ("voice_filter_unlocked", "Voice Filter", True, "toggle_admin_voice"),
    ("profiles_unlocked", "Multi-Profile", True, "toggle_admin_profiles"),
    ("official_channel_reminders_enabled", "Channel 48h", True, "toggle_admin_reminders"),
]


def _build_admin_features_panel(toggles):
    buttons = []
    row = []
    for key, label, default_val, _legacy_cb in _ADMIN_FEATURE_TOGGLE_DEFS:
        unlocked = bool((toggles or {}).get(key, default_val))
        btn_label = f"{'🔒' if unlocked else '🔓'} {label}"
        row.append(Button.inline(btn_label, f"toggle_admin_feat:{key}".encode("utf-8")))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([Button.inline("🔙 Back", b"admin_panel")])
    msg = (
        f"🎛️ **Admin Feature Toggles ({len(_ADMIN_FEATURE_TOGGLE_DEFS)} Features)**\n\n"
        "• Showing `🔒 Name` means **Currently UNLOCKED** — tap to **Lock**.\n"
        "• Showing `🔓 Name` means **Currently LOCKED** — tap to **Unlock**."
    )
    return msg, buttons


async def open_feature_in_bot(event, chat_id, feature_key, respond_mode=True):
    """Run or open any WP Relay feature directly via bot slash command, deep link, or inline Go button."""
    from database_manager import _VALID_FEATURE_KEYS, get_feature_toggles
    key = str(feature_key or "links").strip().lower()
    alias_map = {
        "word": "replacements",
        "words": "replacements",
        "text_swaps": "replacements",
        "link": "links",
        "link_rules": "links",
        "branding": "links",
        "source": "sources",
        "target": "targets",
        "buttons": "cta",
        "photo": "image",
        "banner": "image",
        "mines": "signals",
        "mines_signals": "signals",
        "signal_images": "signals",
        "signal": "signals",
        "vid": "video",
        "pacer": "drip",
        "drip_posting": "drip",
        "quiet": "sleep",
        "delete": "deletion",
        "del": "deletion",
        "filters": "settings",
        "filter": "settings",
        "payment": "payment",
        "payments": "payment",
        "account": "payment",
        "accounts": "payment",
        "bank": "payment",
        "strip": "payment",
        "howto": "instructions",
        "help": "instructions",
        "guide": "instructions",
        "profile": "profiles",
        "profiles": "profiles",
    }
    key = alias_map.get(key, key)
    if key not in _VALID_FEATURE_KEYS:
        key = "links"

    root_data = get_user_data(chat_id)
    if key == "profiles":
        txt, btns = _build_profiles_menu(chat_id, root_data)
        await event.respond(txt, buttons=btns)
        return
    user_data = get_profile_view(root_data, _eff_profile_id(chat_id, root_data))
    has_session = bool(root_data.get("session_string", ""))
    toggles = get_feature_toggles() or {}

    async def reply(msg_txt, btns=None):
        if respond_mode:
            await event.respond(msg_txt, buttons=btns)
        else:
            await event.respond(msg_txt, buttons=btns)

    if key == "instructions":
        user_states[chat_id] = None
        text, buttons = _get_instructions_menu()
        await reply(text, buttons)
        return

    if not has_session:
        await reply(
            "🔑 **Connect Your Account First**\n\n"
            "Link your Telegram account first so the bot can apply and run this feature for your channels.",
            [[Button.inline("🔑 Connect Account", b"connect_account")], [Button.inline("📖 How to Use", b"menu_instructions")]]
        )
        return

    if key == "links":
        if not toggles.get("link_rules_unlocked", True) and not is_admin(chat_id):
            await reply("🔒 Links & Branding is currently locked by the Administrator.", [[Button.inline("🏠 Main Menu", b"back")]])
            return
        user_states[chat_id] = "waiting_for_link"
        await reply(
            _format_links_menu_text(user_data),
            [[Button.inline("🔙 Modification Rules", b"back_modifications")], [Button.inline("🏠 Main Menu", b"back")]]
        )
        return

    if key == "replacements":
        if not toggles.get("word_swap_unlocked", True) and not is_admin(chat_id):
            await reply("🔒 Word Swapper is currently locked by the Administrator.", [[Button.inline("🏠 Main Menu", b"back")]])
            return
        swaps = user_data.get("text_swaps", {})
        msg = "**✏️ Word Swapper**\n\nCurrent Swaps:\n"
        if not swaps:
            msg += "*(No words are currently being swapped)*\n"
        for old, new in swaps.items():
            msg += f"• `{old}` ➡️ `{new}`\n"
        user_states[chat_id] = {"step": "waiting_for_old_word"}
        msg += "\n**What word or phrase do you want to FIND in incoming messages?**"
        await reply(msg, [[Button.inline("🔙 Back", b"back_modifications")]])
        return

    if key == "sources":
        user_states[chat_id] = "waiting_for_sources"
        current = ", ".join(user_data.get("sources", []))
        await reply(
            f"**📌 Edit Sources**\n\nCurrent Sources:\n`{current or '(none)'}`\n\n"
            "👉 **Forward any message** from a source channel here to add/remove it, or send `@username`, `-100` ID, or `https://t.me/c/...` link.\n"
            "Type `CLEAR` to remove all or `/cancel` to exit.",
            [[Button.inline("🔙 Main Menu", b"back")]]
        )
        return

    if key == "targets":
        user_states[chat_id] = "waiting_for_targets"
        current = ", ".join(user_data.get("targets", []))
        await reply(
            f"**🎯 Edit Targets**\n\nCurrent Targets:\n`{current or '(none)'}`\n\n"
            "👉 **Forward any message** from a target channel here to add/remove it, or send `@username`, `-100` ID, or `https://t.me/c/...` link.\n"
            "Type `CLEAR` to remove all or `/cancel` to exit.",
            [[Button.inline("🔙 Main Menu", b"back")]]
        )
        return

    if key == "cta":
        if not is_pro(chat_id):
            await reply("💎 **CTA Action Buttons [PRO]** requires an active PRO plan. Contact @apklord55.", [[Button.inline("🏠 Main Menu", b"back")]])
            return
        if not toggles.get("cta_buttons_unlocked", True) and not is_admin(chat_id):
            await reply("🔒 This feature is currently locked by the Administrator.", [[Button.inline("🏠 Main Menu", b"back")]])
            return
        btns = user_data.get("cta_buttons", [])
        msg = "🧲 **Call-to-Action Buttons [PRO]**\n\n"
        if not btns:
            msg += "No CTA buttons attached yet."
        else:
            msg += "Current active CTA buttons:\n\n" + "\n".join(f"{i+1}. `{b['text']}` -> {b['url']}" for i, b in enumerate(btns))
        await reply(msg, [[Button.inline("➕ Add Button", b"cta_add"), Button.inline("🗑 Clear All", b"cta_clear")], [Button.inline("🔙 Back", b"menu_modifications")]])
        return

    if key == "image":
        if not toggles.get("image_swap_unlocked", True) and not is_admin(chat_id):
            await reply("🔒 **Image Branding** is currently disabled by the Admin.", [[Button.inline("🔙 Back", b"back_modifications")]])
            return
        user_states[chat_id] = "waiting_for_image"
        current_url = user_data.get("image_swap_url", "")
        current_path = user_data.get("image_swap_path", "")
        is_enabled = user_data.get("image_override_enabled", True)
        status = "Custom Photo Uploaded" if current_path else (current_url or "None")
        toggle_btn = "🔴 Turn OFF" if is_enabled else "🟢 Turn ON"
        await reply(
            f"**🖼 Image Branding**\n\n📸 **Image Overwrite:** `{status}`\nStatus: {'**ENABLED**' if is_enabled else '**DISABLED**'}\n\n"
            "👉 **Send a Photo** or paste an image URL right now (or `CLEAR` to remove).",
            [[Button.inline(toggle_btn, b"toggle_image")], [Button.inline("🔙 Back", b"back_modifications")]]
        )
        return

    if key == "signals":
        if not toggles.get("signal_images_unlocked", True) and not is_admin(chat_id):
            await reply("🔒 **Mines Signal Images** is currently disabled by the Admin.", [[Button.inline("🔙 Back", b"back_modifications")]])
            return
        user_states[chat_id] = "waiting_for_signal_images"
        txt, btns = _format_signals_menu(user_data)
        await reply(txt, btns)
        return

    if key == "video":
        if not is_pro(chat_id):
            await reply("💎 **Video Swapper [PRO]** requires an active PRO plan. Contact @apklord55.", [[Button.inline("🏠 Main Menu", b"back")]])
            return
        if not toggles.get("video_swap_unlocked", True) and not is_admin(chat_id):
            await reply("🔒 Video Swapper is currently locked by the Administrator.", [[Button.inline("🏠 Main Menu", b"back")]])
            return
        user_states[chat_id] = "waiting_for_video"
        current_url = user_data.get("video_swap_url", "")
        current_path = user_data.get("video_swap_path", "")
        is_enabled = user_data.get("video_override_enabled", True)
        status = "Custom Video Uploaded" if current_path else (current_url or "None")
        toggle_btn = " 🔴 Turn OFF" if is_enabled else " 🟢 Turn ON"
        await reply(
            f"🎥 **Video Swapper [PRO]**\n\n**Current Override:** {status}\n**Status:** {'Active' if is_enabled else 'Inactive'}\n\n"
            "Send a **Video File** or direct **Video URL** (or type `CLEAR` to remove).",
            [[Button.inline(toggle_btn, b"toggle_video_override")], [Button.inline("🔙 Back", b"back_modifications")]]
        )
        return

    if key == "drip":
        if not toggles.get("drip_posting_unlocked", False) and not is_admin(chat_id):
            await reply("🔒 Drip Posting is currently locked by the Administrator.", [[Button.inline("🏠 Main Menu", b"back")]])
            return
        interval = user_data.get("drip_interval", 0)
        queue_len = len(user_data.get("drip_queue", []))
        status = f"✅ ON ({interval}s)" if interval > 0 else "❌ OFF"
        await reply(
            f"🕒 **Drip Posting (Pro Feature)**\n\n**Status:** {status}\n**Messages in Queue:** {queue_len}\n\n👇 **Pick how often to post:**",
            [
                [Button.inline("⚡ 30 seconds", b"drip_30"), Button.inline("⏱ 1 minute", b"drip_60")],
                [Button.inline("🕑 2 minutes", b"drip_120"), Button.inline("🕔 5 minutes", b"drip_300")],
                [Button.inline("🕙 10 minutes", b"drip_600"), Button.inline("🕧 30 minutes", b"drip_1800")],
                [Button.inline("🕐 1 hour", b"drip_3600"), Button.inline("✏️ Custom (seconds)", b"drip_custom")],
                [Button.inline("❌ Disable Drip", b"drip_0")],
                [Button.inline("🔙 Back", b"back_autoposting")],
            ]
        )
        return

    if key == "sleep":
        if not toggles.get("sleep_mode_unlocked", False) and not is_admin(chat_id):
            await reply("🔒 Sleep Mode is currently locked by the Administrator.", [[Button.inline("🏠 Main Menu", b"back")]])
            return
        sm = user_data.get("sleep_mode", {})
        status = "✅ ON" if sm.get("enabled", False) else "❌ OFF"
        await reply(
            f"💤 **Sleep Mode / Blackout Window**\n\n**Status:** {status}\n"
            f"**Start:** {sm.get('start_time', '22:00')} | **End:** {sm.get('end_time', '08:00')} | **UTC Offset:** {sm.get('timezone_offset', 0)}",
            [[Button.inline("Toggle ON/OFF", b"sleep_toggle")], [Button.inline("✏️ Edit Times", b"sleep_edit")], [Button.inline("🔙 Back", b"back_autoposting")]]
        )
        return

    if key == "deletion":
        if not toggles.get("deletion_unlocked", False) and not is_admin(chat_id):
            await reply("🔒 Deletion Suite is currently locked by the Administrator.", [[Button.inline("🏠 Main Menu", b"back")]])
            return
        mirror = user_data.get("mirror_delete", False)
        auto_limit = user_data.get("auto_delete_limit", 0)
        pin = user_data.get("deletion_pin", None)
        await reply(
            f"🗑️ **Deletion Suite [PRO]**\n\n"
            f"**Mirror Delete:** {'✅ ON' if mirror else '❌ OFF'}\n"
            f"**Auto-Delete Limit:** {f'Keep Last {auto_limit}' if auto_limit > 0 else '❌ OFF'}\n"
            f"**Security PIN:** {'✅ SET' if pin else '❌ NOT SET'}",
            [
                [Button.inline(f"🪞 Mirror Delete: {'✅' if mirror else '❌'}", b"del_toggle_mirror"), Button.inline("⏱️ Auto-Delete Limit", b"del_set_limit")],
                [Button.inline("🔐 Set Security PIN", b"del_set_pin"), Button.inline("🗑️ Wipe: Last 10", b"wipe_10")],
                [Button.inline("💣 Wipe: Last 50", b"wipe_50"), Button.inline("📅 Wipe: Today", b"wipe_today")],
                [Button.inline("🔙 Back", b"back")],
            ]
        )
        return

    if key == "payment":
        if not toggles.get("payment_strip_unlocked", True) and not is_admin(chat_id):
            await reply("🔒 **Payment Details Guard** is currently disabled by the Admin.", [[Button.inline("🔙 Back", b"back_modifications")]])
            return
        user_states[chat_id] = "waiting_for_payment_replace"
        txt, btns = _format_payment_menu(user_data)
        await reply(txt, btns)
        return

    if key == "settings":
        d_status = "✅ ON" if user_data.get("smart_delay_enabled", False) else "❌ OFF"
        strip_on = bool(user_data.get("strip_payment_details", False))
        pay_mode = str(user_data.get("payment_details_mode") or "strip").lower()
        pay_rep = bool(str(user_data.get("payment_replacement_text") or "").strip())
        s_status = "❌ OFF" if not strip_on else ("🔄 REPLACE" if (pay_mode == "replace" and pay_rep) else "🧹 STRIP ON")
        v_status = "✅ ON" if user_data.get("disable_voicenotes", False) else "❌ OFF"
        await reply(
            f"⚙️ **Advanced Settings Panel**\n\n"
            f"**1. Smart Delay (Anti-Ban):** {d_status}\n"
            f"**2. Account Strip / Replace:** {s_status}\n"
            f"**3. Skip Audio & Voice Notes:** {v_status}",
            [
                [Button.inline(f"Smart Delay [PRO 💎]: {d_status}", b"toggle_smart_delay")],
                [Button.inline(f"Account Stripper: {s_status}", b"toggle_anti_payment")],
                [Button.inline("💵 Replace / Edit Account Details", b"menu_payment")],
                [Button.inline(f"Skip Audio/Voice [PRO 💎]: {v_status}", b"toggle_skip_voice")],
                [Button.inline("🔙 Back", b"back")]
            ]
        )
        return


@bot.on(events.NewMessage(pattern=r'^/start(?:\s+(.+))?$'))
async def start(event):
    chat_id = event.chat_id
    
    if not is_tenant(chat_id):
        welcome_msg = (
            "👋 **Welcome to WP Relay!**\n\n"
            "You currently do not have an active subscription or your ID has not been registered.\n\n"
            f"Your Chat ID is: `{chat_id}`\n\n"
            "Please contact the administrator **@apklord55** to get access or activate your account."
        )
        await event.respond(welcome_msg)
        return
        
    user_states[chat_id] = None
    
    user_data = get_user_data(chat_id)
    is_paused = user_data.get('pro_paused') or (user_data.get('pro_expired_at') and not is_pro(chat_id))
    if is_admin(chat_id):
        badge = " 💎 [PRO LIFETIME]"
    elif is_paused:
        badge = " 🔴 [PRO EXPIRED — PAUSED]"
    elif is_pro(chat_id):
        badge = " 💎 [PRO]"
    else:
        badge = " 🟢 [FREE]"
    
    sender = await event.get_sender()
    first = getattr(sender, 'first_name', '') or ''
    last = getattr(sender, 'last_name', '') or ''
    uname = getattr(sender, 'username', '') or ''
    disp = f"{first} {last}".strip()
    if uname:
        disp = f"{disp} (@{uname})" if disp else f"@{uname}"
    if disp and user_data.get('display_name') != disp:
        user_data['display_name'] = disp
        save_user_data(chat_id, user_data)
    name = first or uname or "User"

    if is_paused and not is_admin(chat_id):
        msg = (
            f"👋 Hi, **{name}**!{badge}\n\n"
            f"⛔ **FORWARDING & FEATURES ARE PAUSED**\n\n"
            f"Your PRO subscription has expired. All channel relays, anti-ban jitter delays, watermark replacements, and features are currently **frozen**.\n\n"
            f"Your destination channels will not receive new messages until your subscription is renewed.\n\n"
            f"👉 Contact Administrator @apklord55 to unpause your service immediately."
        )
        buttons = [
            [Button.url("💎 Renew PRO (Unpause) ↗", "https://t.me/apklord55")],
            [Button.inline("🔄 Check Status", b"status_check")]
        ]
        await event.respond(msg, buttons=buttons)
        return
    
    start_arg = ""
    try:
        start_arg = (event.pattern_match.group(1) or "").strip()
    except Exception:
        start_arg = ""
    if start_arg.lower().startswith("feat_"):
        feat_key = start_arg[5:].strip().lower()
        if feat_key not in ("profiles", "profile") and _has_multi_profiles(chat_id, user_data) and _get_selected_profile_id(chat_id, user_data) is None:
            pending_profile_action[chat_id] = ("feat", feat_key)
            p_txt, p_btns = _build_profile_picker_panel(chat_id, user_data)
            await event.respond(p_txt, buttons=p_btns)
            return
        await open_feature_in_bot(event, chat_id, feat_key, respond_mode=True)
        return

    if _has_multi_profiles(chat_id, user_data):
        active_profiles.pop(chat_id, None)
        pending_profile_action[chat_id] = ("menu", None)
        p_txt, p_btns = _build_profile_picker_panel(chat_id, user_data)
        await event.respond(p_txt, buttons=p_btns)
        return

    if not user_data.get('session_string'):
        msg = f"👋 Hi, **{name}**! Welcome to the **WP Relay Dashboard**!{badge}\n\nYour forwarding engine is currently **Disconnected**. Please click **🔑 Connect Account** below to securely link your Telegram account and start forwarding messages."
    else:
        msg = f"👋 Hi, **{name}**! Welcome to the **WP Relay Dashboard**!{badge}\n\nManage your forwarding rules, channels, and replacements directly from this menu."
        
    await event.respond(msg, buttons=get_main_keyboard(chat_id))


@bot.on(events.NewMessage(pattern=r'^/(feature|go)(?:\s+([a-zA-Z0-9_]+))?$'))
async def feature_cmd_handler(event):
    chat_id = event.chat_id
    if not is_tenant(chat_id):
        await event.respond(f"Unauthorized. Your Chat ID is `{chat_id}`. Contact @apklord55.")
        return
    user_data = get_user_data(chat_id)
    if (user_data.get('pro_paused') or (user_data.get('pro_expired_at') and not is_pro(chat_id))) and not is_admin(chat_id):
        await event.respond("⛔ Your PRO subscription is paused. Contact @apklord55 to renew.")
        return
    arg = (event.pattern_match.group(2) or "").strip().lower()
    if not arg:
        await event.respond(
            "🧭 **Available Bot Feature Commands:**\n\n"
            "`/links` • `/signals` • `/payment` • `/words` • `/sources`\n"
            "`/targets` • `/profiles` • `/cta` • `/image` • `/video`\n"
            "`/drip` • `/sleep` • `/deletion` • `/settings` • `/guide`",
            buttons=get_main_keyboard(chat_id)
        )
        return
    if arg not in ("profiles", "profile") and _has_multi_profiles(chat_id, user_data) and _get_selected_profile_id(chat_id, user_data) is None:
        pending_profile_action[chat_id] = ("feat", arg)
        p_txt, p_btns = _build_profile_picker_panel(chat_id, user_data)
        await event.respond(p_txt, buttons=p_btns)
        return
    await open_feature_in_bot(event, chat_id, arg, respond_mode=True)


@bot.on(events.NewMessage(pattern=r'^/(links|signals|mines|payment|account|words|sources|targets|cta|image|video|drip|sleep|deletion|settings|guide|howto|profiles|profile)(?:@\w+)?$'))
async def direct_feature_slash_handler(event):
    chat_id = event.chat_id
    if not is_tenant(chat_id):
        await event.respond(f"Unauthorized. Your Chat ID is `{chat_id}`. Contact @apklord55.")
        return
    user_data = get_user_data(chat_id)
    if (user_data.get('pro_paused') or (user_data.get('pro_expired_at') and not is_pro(chat_id))) and not is_admin(chat_id):
        await event.respond("⛔ Your PRO subscription is paused. Contact @apklord55 to renew.")
        return
    cmd = (event.pattern_match.group(1) or "").strip().lower()
    if cmd not in ("profiles", "profile") and _has_multi_profiles(chat_id, user_data) and _get_selected_profile_id(chat_id, user_data) is None:
        pending_profile_action[chat_id] = ("feat", cmd)
        p_txt, p_btns = _build_profile_picker_panel(chat_id, user_data)
        await event.respond(p_txt, buttons=p_btns)
        return
    await open_feature_in_bot(event, chat_id, cmd, respond_mode=True)

@bot.on(events.CallbackQuery)
async def callback(event):
    chat_id = event.chat_id
    
    if not is_tenant(chat_id):
        await event.answer("Unauthorized. Contact @apklord55", alert=True)
        return
        
    data = event.data.decode('utf-8')
    
    # Check if PRO subscription is expired and paused
    user_data = get_user_data(chat_id)
    is_paused = user_data.get('pro_paused') or (user_data.get('pro_expired_at') and not is_pro(chat_id))
    if is_paused and not is_admin(chat_id):
        if data in ["status", "status_check"]:
            if not (user_data.get('pro_paused') or (user_data.get('pro_expired_at') and not is_pro(chat_id))):
                await event.answer("🎉 PRO Unpaused! Loading dashboard...", alert=True)
                await event.edit(buttons=get_main_keyboard(chat_id))
                return
            await event.answer("⛔ Forwarding is still PAUSED. Please contact @apklord55 to renew and unpause.", alert=True)
            return
        await event.answer("⛔ Your PRO license has expired. All features and forwarders are paused. Contact @apklord55 to unpause.", alert=True)
        return

    try:
        # --- PROFILE PICKER & MANAGEMENT (Native Bot keeps emojis; profile names are plain text) ---
        if data == "switch_profile":
            toggles = get_feature_toggles() or {}
            if not is_profiles_feature_unlocked(chat_id, toggles=toggles):
                await event.answer("🔒 Multi-Profile is currently locked by the Administrator.", alert=True)
                p_txt, p_btns = _build_profiles_menu(chat_id, user_data)
                await event.edit(p_txt, buttons=p_btns)
                return
            user_states[chat_id] = None
            active_profiles.pop(chat_id, None)
            p_txt, p_btns = _build_profile_picker_panel(chat_id, user_data)
            await event.edit(p_txt, buttons=p_btns)
            return

        elif data == "menu_profiles":
            user_states[chat_id] = None
            p_txt, p_btns = _build_profiles_menu(chat_id, user_data)
            await event.edit(p_txt, buttons=p_btns)
            return

        elif data.startswith("select_profile:"):
            toggles = get_feature_toggles() or {}
            req_pid = normalize_profile_id(data.split(":", 1)[1])
            if req_pid == "2" and not is_profiles_feature_unlocked(chat_id, toggles=toggles):
                await event.answer("🔒 Multi-Profile is currently locked by the Administrator.", alert=True)
                p_txt, p_btns = _build_profiles_menu(chat_id, user_data)
                await event.edit(p_txt, buttons=p_btns)
                return
            if req_pid == "2" and (not is_vip_user(chat_id, user_data) or not has_profile_2(user_data)):
                await event.answer("💎 Profiles is a VIP (Lifetime PRO) feature. Message @apklord55.", alert=True)
                p_txt, p_btns = _build_profiles_menu(chat_id, user_data)
                await event.edit(p_txt, buttons=p_btns)
                return
            active_profiles[chat_id] = req_pid
            user_states[chat_id] = None
            pname = get_profile_name(user_data, req_pid)
            pending = pending_profile_action.pop(chat_id, None)
            await event.answer(f"✅ Profile selected: {pname}")
            if pending and pending[0] == "feat" and pending[1]:
                await open_feature_in_bot(event, chat_id, pending[1], respond_mode=True)
                return
            await event.edit(
                f"✅ Active profile: **{pname}**\n\nManage forwarding rules, channels, and settings for this profile below.",
                buttons=get_main_keyboard(chat_id)
            )
            return

        elif data == "profile_create":
            toggles = get_feature_toggles() or {}
            if not is_profiles_feature_unlocked(chat_id, toggles=toggles):
                await event.answer("🔒 Multi-Profile is currently locked by the Administrator.", alert=True)
                p_txt, p_btns = _build_profiles_menu(chat_id, user_data)
                await event.edit(p_txt, buttons=p_btns)
                return
            if not is_vip_user(chat_id, user_data):
                await event.answer("💎 VIP (Lifetime PRO) only. Message @apklord55 to upgrade.", alert=True)
                p_txt, p_btns = _build_profiles_menu(chat_id, user_data)
                await event.edit(p_txt, buttons=p_btns)
                return
            if has_profile_2(user_data):
                await event.answer("⚠️ Maximum of 2 profiles reached.", alert=True)
                p_txt, p_btns = _build_profiles_menu(chat_id, user_data)
                await event.edit(p_txt, buttons=p_btns)
                return
            user_states[chat_id] = {"step": "waiting_for_profile_create_name"}
            await event.edit(
                "➕ **Create Profile 2**\n\nReply with a plain-text name for Profile 2 (max 24 characters, no emojis).\nExample: `Affiliate`",
                buttons=[[Button.inline("❌ Cancel", b"menu_profiles")]]
            )
            return

        elif data.startswith("profile_rename:"):
            toggles = get_feature_toggles() or {}
            if not is_profiles_feature_unlocked(chat_id, toggles=toggles):
                await event.answer("🔒 Multi-Profile is currently locked by the Administrator.", alert=True)
                p_txt, p_btns = _build_profiles_menu(chat_id, user_data)
                await event.edit(p_txt, buttons=p_btns)
                return
            req_pid = normalize_profile_id(data.split(":", 1)[1])
            if not is_vip_user(chat_id, user_data):
                await event.answer("💎 VIP (Lifetime PRO) only. Message @apklord55 to upgrade.", alert=True)
                return
            if req_pid == "2" and not has_profile_2(user_data):
                await event.answer("⚠️ Profile 2 has not been created yet.", alert=True)
                return
            user_states[chat_id] = {"step": "waiting_for_profile_rename", "profile_id": req_pid}
            cur_name = get_profile_name(user_data, req_pid)
            await event.edit(
                f"✏️ **Rename Profile {req_pid}**\n\nCurrent name: `{cur_name}`\n\nReply with a new plain-text name (max 24 characters, no emojis).",
                buttons=[[Button.inline("❌ Cancel", b"menu_profiles")]]
            )
            return

        elif data in ("profile_pause:2", "profile_resume:2"):
            toggles = get_feature_toggles() or {}
            if not is_profiles_feature_unlocked(chat_id, toggles=toggles):
                await event.answer("🔒 Multi-Profile is currently locked by the Administrator.", alert=True)
                p_txt, p_btns = _build_profiles_menu(chat_id, user_data)
                await event.edit(p_txt, buttons=p_btns)
                return
            paused_val = (data == "profile_pause:2")
            updated_root, p_err = set_profile_paused(chat_id, "2", paused=paused_val)
            if p_err:
                await event.answer(p_err, alert=True)
                return
            await event.answer("⏸️ Profile 2 paused." if paused_val else "▶️ Profile 2 resumed.")
            p_txt, p_btns = _build_profiles_menu(chat_id, updated_root)
            await event.edit(p_txt, buttons=p_btns)
            return

        elif data == "profile_delete_confirm:2":
            p2_name = get_profile_name(user_data, "2")
            await event.edit(
                f"🗑️ **Delete {p2_name}?**\n\nThis removes Profile 2 and its saved sources, targets, and rules. Profile 1 will not be affected.",
                buttons=[
                    [Button.inline("🗑️ Confirm Delete Profile 2", b"profile_delete:2")],
                    [Button.inline("🔙 Cancel", b"menu_profiles")],
                ]
            )
            return

        elif data == "profile_delete:2":
            updated_root, _ = delete_profile_2(chat_id)
            active_profiles[chat_id] = "1"
            await event.answer("🗑️ Profile 2 deleted.")
            p_txt, p_btns = _build_profiles_menu(chat_id, updated_root)
            await event.edit(p_txt, buttons=p_btns)
            return

        # Gate multi-profile users before entering any non-admin feature menu
        _exempt_prefixes = ("admin_", "toggle_admin_", "ai_", "pro_", "check_official_join", "menu_about", "menu_support", "suggest_feature", "status", "status_check")
        _auth_flow_cmds = ("connect_account", "manual_session", "login_phone", "login_qr", "resend_code", "disconnect_account")
        if (
            _has_multi_profiles(chat_id, user_data)
            and _get_selected_profile_id(chat_id, user_data) is None
            and not data.startswith(_exempt_prefixes)
            and not (not user_data.get('session_string') and data in _auth_flow_cmds)
        ):
            pending_profile_action[chat_id] = ("menu", None)
            p_txt, p_btns = _build_profile_picker_panel(chat_id, user_data)
            await event.edit(p_txt, buttons=p_btns)
            return

        if data in ["status", "status_check"]:
            await event.answer("Refreshing status...")
            await event.edit(buttons=get_main_keyboard(chat_id))
            return
            
        elif data == "menu_about":
            user_states[chat_id] = None
            about_text = (
                "ℹ️ **About WP Relay**\n\n"
                "**Version:** 2.0.0 (Multi-Tenant Pro)\n"
                "**Developed by:** @apklord55\n\n"
                "This engine was custom-built to provide the fastest, most reliable, and secure automated forwarding experience on Telegram. "
                "For inquiries, custom bot development, or technical support, please contact the developer."
            )
            await event.edit(about_text, buttons=[[Button.inline("🔙 Back", b"back")]])
            return
            
        elif data == "suggest_feature":
            user_states[chat_id] = "waiting_for_feedback"
            await event.edit(
                "💡 **What should we build next?**\n\n"
                "Please type your feature request, idea, or anything you want improved.\n"
                "I will send it directly to the Developer!\n\n"
                "*(Send /cancel to abort)*",
                buttons=[[Button.inline("🔙 Back", b"main_menu")]]
            )
            
        elif data == "menu_support":
            user_states[chat_id] = None
            support_text = (
                "💬 **24/7 Technical Support**\n\n"
                "If you are experiencing issues or need help configuring your targets and sources, please contact the developer directly:\n\n"
                "👉 **Contact:** @apklord55"
            )
            await event.edit(support_text, buttons=[[Button.inline("🔙 Back", b"back")]])
            return
            
        elif data == "back":
            user_states[chat_id] = None
            badge = " 💎 [PRO LIFETIME]" if is_admin(chat_id) else (" 💎 [PRO]" if is_pro(chat_id) else " 🟢 [FREE]")
            sender = await event.get_sender()
            name = sender.first_name if sender.first_name else (sender.username if sender.username else "User")
            await event.edit(f"👋 Hi, **{name}**! Welcome to the **WP Relay Dashboard**!{badge}", buttons=get_main_keyboard(chat_id))
            return

        # -----------------------------------------------------
        # SETTINGS PANEL & PRO FEATURES
        # -----------------------------------------------------
        elif data == "back_modifications":
            user_states.pop(chat_id, None)
            text = " ⚙️ **Modification Rules**\n\nConfigure how your forwarded messages are edited before they reach the target channels."
            buttons = [
                [Button.inline(" 🖼 Image Branding [PRO 💎]", b"menu_image"), Button.inline(" 🎰 Mines Signal Images", b"menu_signals")],
                [Button.inline(" 🎥 Video Swap [PRO 💎]", b"menu_video"), Button.inline(" 📝 Word Swapper", b"menu_words")],
                [Button.inline(" 🔗 Link & Branding", b"menu_links"), Button.inline(" 🔘 CTA Buttons [PRO 💎]", b"menu_cta")],
                [Button.inline(" 🔙 Back to Main Menu", b"back")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "back_autoposting":
            user_states.pop(chat_id, None)
            user_data = _get_prof(chat_id)
            queue_len = len(user_data.get("drip_queue", []))
            text = f"🚀 **Auto-Posting Suite**\n\nControl the flow of your messages.\n\n**Messages in Queue:** {queue_len}"
            buttons = [
                [Button.inline("🕐 Drip Posting [PRO 💎]", b"menu_drip_posting"), Button.inline("💤 Sleep Mode [PRO 💎]", b"menu_sleep")],
                [Button.inline(f"📥 View Queue ({queue_len})", b"menu_queue")],
                [Button.inline("🔙 Back to Main Menu", b"back")]
            ]
            await event.edit(text, buttons=buttons)
            return
            
        elif data == "menu_modifications":
            text = " ⚙️ **Modification Rules**\n\nConfigure how your forwarded messages are edited before they reach the target channels."
            buttons = [
                [Button.inline(" 🖼 Image Branding [PRO 💎]", b"menu_image"), Button.inline(" 🎰 Mines Signal Images", b"menu_signals")],
                [Button.inline(" 🎥 Video Swap [PRO 💎]", b"menu_video"), Button.inline(" 📝 Word Swapper", b"menu_words")],
                [Button.inline(" 🔗 Link & Branding", b"menu_links"), Button.inline(" 🔘 CTA Buttons [PRO 💎]", b"menu_cta")],
                [Button.inline(" 🔙 Back to Main Menu", b"back")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "menu_autoposting":
            user_data = _get_prof(chat_id)
            queue_len = len(user_data.get("drip_queue", []))
            text = f"🚀 **Auto-Posting Suite**\n\nControl the flow of your messages.\n\n**Messages in Queue:** {queue_len}"
            buttons = [
                [Button.inline("🕐 Drip Posting [PRO 💎]", b"menu_drip_posting"), Button.inline("💤 Sleep Mode [PRO 💎]", b"menu_sleep")],
                [Button.inline(f"📥 View Queue ({queue_len})", b"menu_queue")],
                [Button.inline("🔙 Back to Main Menu", b"back")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "menu_sleep":
            toggles = get_feature_toggles()
            if not toggles.get("sleep_mode_unlocked", False) and not is_admin(chat_id):
                await event.answer("👨‍🍳 Still cooking... This feature is locked by the Admin.", alert=True)
                return
                
            user_data = _get_prof(chat_id)
            sleep_mode = user_data.get("sleep_mode", {})
            
            is_enabled = sleep_mode.get("enabled", False)
            start_t = sleep_mode.get("start_time", "22:00")
            end_t = sleep_mode.get("end_time", "08:00")
            offset = sleep_mode.get("timezone_offset", 0)
            
            status = "✅ ON" if is_enabled else "❌ OFF"
            text = (
                "💤 **Sleep Mode / Blackout Window**\n\n"
                "Hold all incoming messages during specific hours and drip them out in the morning.\n\n"
                f"**Status:** {status}\n"
                f"**Start Time:** {start_t}\n"
                f"**End Time:** {end_t}\n"
                f"**Timezone Offset (UTC):** {offset}\n\n"
                "Use the buttons below to configure your sleep window."
            )
            buttons = [
                [Button.inline("Toggle ON/OFF", b"sleep_toggle")],
                [Button.inline("✏️ Edit Times", b"sleep_edit")],
                [Button.inline("🔙 Back", b"back_autoposting")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "sleep_toggle":
            user_data = _get_prof(chat_id)
            sleep_mode = user_data.get("sleep_mode", {})
            sleep_mode["enabled"] = not sleep_mode.get("enabled", False)
            user_data["sleep_mode"] = sleep_mode
            _save_prof(chat_id, user_data)
            await event.answer("Sleep Mode toggled!", alert=False)
            
            # Refresh menu
            is_enabled = sleep_mode.get("enabled", False)
            start_t = sleep_mode.get("start_time", "22:00")
            end_t = sleep_mode.get("end_time", "08:00")
            offset = sleep_mode.get("timezone_offset", 0)
            status = "✅ ON" if is_enabled else "❌ OFF"
            text = (
                "💤 **Sleep Mode / Blackout Window**\n\n"
                "Hold all incoming messages during specific hours and drip them out in the morning.\n\n"
                f"**Status:** {status}\n"
                f"**Start Time:** {start_t}\n"
                f"**End Time:** {end_t}\n"
                f"**Timezone Offset (UTC):** {offset}\n\n"
                "Use the buttons below to configure your sleep window."
            )
            buttons = [
                [Button.inline("Toggle ON/OFF", b"sleep_toggle")],
                [Button.inline("✏️ Edit Times", b"sleep_edit")],
                [Button.inline("🔙 Back", b"back_autoposting")]
            ]
            await event.edit(text, buttons=buttons)
            return
            
        elif data == "sleep_edit":
            user_states[chat_id] = {"step": "waiting_for_sleep_settings"}
            await event.edit(
                "✏️ **Edit Sleep Settings**\n\n"
                "Please reply with your settings in this exact format:\n"
                "`[Start Time] - [End Time] - [UTC Offset]`\n\n"
                "**Example:**\n"
                "`22:00 - 08:00 - -5`\n"
                "*(This means 10 PM to 8 AM in EST timezone)*\n\n"
                "**Example 2 (London/UTC):**\n"
                "`23:00 - 07:00 - 0`\n\n"
                "Please reply with your times (24-hour format):",
                buttons=[[Button.inline("🔙 Cancel", b"back_autoposting")]]
            )
            return

        elif data == "menu_queue":
            user_data = _get_prof(chat_id)
            queue = user_data.get("drip_queue", [])
            
            if not queue:
                await event.edit("📥 **Message Queue**\n\nYour queue is currently empty.", buttons=[[Button.inline("🔙 Back", b"back_autoposting")]])
                return
                
            text = f"📥 **Message Queue** ({len(queue)} messages)\n\n"
            for i, q in enumerate(queue[:10]):
                text += f"**{i+1}.** {q.get('preview', '[Media]')}\n"
                
            if len(queue) > 10:
                text += f"\n*...and {len(queue)-10} more.*"
                
            buttons = [
                [Button.inline("▶️ Forward All Now", b"queue_forward_all")],
                [Button.inline("❌ Cancel All", b"queue_clear")],
                [Button.inline("🔙 Back", b"back_autoposting")]
            ]
            await event.edit(text, buttons=buttons)
            return
            
        elif data == "queue_forward_all":
            user_data = _get_prof(chat_id)
            user_data["drip_interval"] = 0
            user_data["sleep_mode"] = user_data.get("sleep_mode", {})
            user_data["sleep_mode"]["enabled"] = False
            _save_prof(chat_id, user_data)
            await event.answer("Queue flushing initiated! Sleep mode & Drip interval have been disabled to allow instant sending.", alert=True)
            await event.edit("✅ **Queue Flushed**\n\nAll messages will be sent momentarily.", buttons=[[Button.inline("🔙 Back", b"back_autoposting")]])
            return
            
        elif data == "queue_clear":
            user_data = _get_prof(chat_id)
            user_data["drip_queue"] = []
            _save_prof(chat_id, user_data)
            await event.answer("Queue cleared!", alert=True)
            await event.edit("🗑️ **Queue Cleared**\n\nAll held messages have been deleted.", buttons=[[Button.inline("🔙 Back", b"back_autoposting")]])
            return

        elif data == "menu_drip_posting":
            toggles = get_feature_toggles()
            if not toggles.get("drip_posting_unlocked", False) and not is_admin(chat_id):
                await event.answer("👨‍🍳 Still cooking... This feature is locked by the Admin.", alert=True)
                return
                
            user_data = _get_prof(chat_id)
            interval = user_data.get("drip_interval", 0)
            queue_len = len(user_data.get("drip_queue", []))
            
            if interval > 0:
                if interval < 60:
                    readable = f"{interval} seconds"
                elif interval % 60 == 0:
                    readable = f"{interval // 60} minute(s)"
                else:
                    readable = f"{interval // 60}m {interval % 60}s"
                status = f"✅ ON (every {readable})"
            else:
                status = "❌ OFF"
            text = (
                "🕒 **Drip Posting (Pro Feature)**\n\n"
                "Instead of forwarding messages instantly, Drip Posting queues them and sends one by one at your chosen interval.\n\n"
                f"**Status:** {status}\n"
                f"**Messages in Queue:** {queue_len}\n\n"
                "👇 **Pick how often you want to post:**"
            )
            buttons = [
                [Button.inline("⚡ 30 seconds", b"drip_30"), Button.inline("⏱ 1 minute", b"drip_60")],
                [Button.inline("🕑 2 minutes", b"drip_120"), Button.inline("🕔 5 minutes", b"drip_300")],
                [Button.inline("🕙 10 minutes", b"drip_600"), Button.inline("🕧 30 minutes", b"drip_1800")],
                [Button.inline("🕐 1 hour", b"drip_3600"), Button.inline("✏️ Custom (seconds)", b"drip_custom")],
                [Button.inline("❌ Disable Drip", b"drip_0")],
                [Button.inline("🔙 Back", b"back_autoposting")],
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data.startswith("drip_"):
            val = data[5:]  # e.g. "30", "60", "0", "custom"
            user_data = _get_prof(chat_id)

            if val == "custom":
                user_states[chat_id] = {"step": "waiting_for_drip"}
                await event.edit(
                    "✏️ **Custom Drip Interval**\n\nType the number of **seconds** you want between each post.\n\nExamples:\n• `10` = 10 seconds\n• `90` = 1 min 30 sec\n• `3600` = 1 hour",
                    buttons=[[Button.inline("🔙 Cancel", b"menu_drip_posting")]]
                )
                return

            seconds = int(val)
            user_data["drip_interval"] = seconds
            if seconds == 0:
                user_data["drip_queue"] = []
                msg = "❌ Drip Posting has been **DISABLED**. Messages will now forward instantly."
            else:
                if seconds < 60:
                    readable = f"{seconds} seconds"
                elif seconds % 60 == 0:
                    readable = f"{seconds // 60} minute(s)"
                else:
                    readable = f"{seconds // 60}m {seconds % 60}s"
                msg = f"✅ Drip Posting **ENABLED**! One message will be sent every **{readable}**."
            _save_prof(chat_id, user_data)
            await event.answer(msg, alert=True)
            # Refresh the drip menu
            queue_len = len(user_data.get("drip_queue", []))
            interval = seconds
            if interval > 0:
                if interval < 60:
                    readable = f"{interval} seconds"
                elif interval % 60 == 0:
                    readable = f"{interval // 60} minute(s)"
                else:
                    readable = f"{interval // 60}m {interval % 60}s"
                status = f"✅ ON (every {readable})"
            else:
                status = "❌ OFF"
            text = (
                "🕒 **Drip Posting (Pro Feature)**\n\n"
                "Instead of forwarding messages instantly, Drip Posting queues them and sends one by one at your chosen interval.\n\n"
                f"**Status:** {status}\n"
                f"**Messages in Queue:** {queue_len}\n\n"
                "👇 **Pick how often you want to post:**"
            )
            buttons = [
                [Button.inline("⚡ 30 seconds", b"drip_30"), Button.inline("⏱ 1 minute", b"drip_60")],
                [Button.inline("🕑 2 minutes", b"drip_120"), Button.inline("🕔 5 minutes", b"drip_300")],
                [Button.inline("🕙 10 minutes", b"drip_600"), Button.inline("🕧 30 minutes", b"drip_1800")],
                [Button.inline("🕐 1 hour", b"drip_3600"), Button.inline("✏️ Custom (seconds)", b"drip_custom")],
                [Button.inline("❌ Disable Drip", b"drip_0")],
                [Button.inline("🔙 Back", b"back_autoposting")],
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "menu_deletion":
            toggles = get_feature_toggles()
            if not toggles.get("deletion_unlocked", False) and not is_admin(chat_id):
                await event.answer("👨‍🍳 Still cooking... This feature is locked by the Admin.", alert=True)
                return
                
            user_data = _get_prof(chat_id)
            pin = user_data.get("deletion_pin", None)
            mirror = user_data.get("mirror_delete", False)
            auto_limit = user_data.get("auto_delete_limit", 0)
            
            status_mirror = "✅ ON" if mirror else "❌ OFF"
            status_limit = f"Keep Last {auto_limit}" if auto_limit > 0 else "❌ OFF"
            status_pin = "✅ SET" if pin else "❌ NOT SET"
            
            text = (
                "🗑️ **Deletion Suite (Pro Feature)**\n\n"
                "Manage how the bot deletes messages in your Target channels.\n\n"
                f"**1. Mirror Delete:** {status_mirror}\n"
                "*(If a message is deleted in the Source channel, delete it in the Target channel too.)*\n\n"
                f"**2. Auto-Delete Limit:** {status_limit}\n"
                "*(Rolling Window: automatically delete older messages to keep the channel clean.)*\n\n"
                f"**3. Security PIN:** {status_pin}\n"
                "*(Required to execute manual wipes to prevent accidental data loss.)*\n\n"
                "👇 **Select an option below:**"
            )
            
            buttons = [
                [Button.inline(f"🪞 Mirror Delete: {'✅' if mirror else '❌'}", b"del_toggle_mirror"), Button.inline("⏱️ Auto-Delete Limit", b"del_set_limit")],
                [Button.inline("🔐 Set Security PIN", b"del_set_pin"), Button.inline("🗑️ Wipe: Last 10", b"wipe_10")],
                [Button.inline("💣 Wipe: Last 50", b"wipe_50"), Button.inline("📅 Wipe: Today", b"wipe_today")],
                [Button.inline("🔙 Back", b"back")]
            ]
            
            await event.edit(text, buttons=buttons)
            return

        elif data == "del_toggle_mirror":
            user_data = _get_prof(chat_id)
            user_data["mirror_delete"] = not user_data.get("mirror_delete", False)
            _save_prof(chat_id, user_data)
            
            # Re-render menu directly
            pin = user_data.get("deletion_pin", None)
            mirror = user_data.get("mirror_delete", False)
            auto_limit = user_data.get("auto_delete_limit", 0)
            status_mirror = "✅ ON" if mirror else "❌ OFF"
            status_limit = f"Keep Last {auto_limit}" if auto_limit > 0 else "❌ OFF"
            status_pin = "✅ SET" if pin else "❌ NOT SET"
            text = (
                "🗑️ **Deletion Suite (Pro Feature)**\n\n"
                "Manage how the bot deletes messages in your Target channels.\n\n"
                f"**1. Mirror Delete:** {status_mirror}\n"
                "*(If a message is deleted in the Source channel, delete it in the Target channel too.)*\n\n"
                f"**2. Auto-Delete Limit:** {status_limit}\n"
                "*(Rolling Window: automatically delete older messages to keep the channel clean.)*\n\n"
                f"**3. Security PIN:** {status_pin}\n"
                "*(Required to execute manual wipes to prevent accidental data loss.)*\n\n"
                "👇 **Select an option below:**"
            )
            buttons = [
                [Button.inline(f"🪞 Mirror Delete: {'✅' if mirror else '❌'}", b"del_toggle_mirror"), Button.inline("⏱️ Auto-Delete Limit", b"del_set_limit")],
                [Button.inline("🔐 Set Security PIN", b"del_set_pin"), Button.inline("🗑️ Wipe: Last 10", b"wipe_10")],
                [Button.inline("💣 Wipe: Last 50", b"wipe_50"), Button.inline("📅 Wipe: Today", b"wipe_today")],
                [Button.inline("🔙 Back", b"back")]
            ]
            await event.edit(text, buttons=buttons)
            return
            
        elif data == "del_set_limit":
            user_states[chat_id] = {"step": "waiting_for_del_limit"}
            await event.edit(
                "⏱️ **Auto-Delete Limit (Rolling Window)**\n\n"
                "How many messages do you want to keep in the Target channel? If you type `50`, the bot will automatically delete the oldest message whenever the 51st message is forwarded.\n\n"
                "Type a number (e.g., `50`). Type `0` to disable.",
                buttons=[[Button.inline("🔙 Cancel", b"menu_deletion")]]
            )
            return
            
        elif data == "del_set_pin":
            user_states[chat_id] = {"step": "waiting_for_new_pin"}
            await event.edit(
                "🔐 **Set Security PIN**\n\n"
                "Please reply with a 4-digit PIN (e.g., `1234`). You will need this PIN to authorize any manual message wipes.",
                buttons=[[Button.inline("🔙 Cancel", b"menu_deletion")]]
            )
            return
            
        elif data.startswith("wipe_"):
            val = data[5:]
            user_data = _get_prof(chat_id)
            if not user_data.get("deletion_pin"):
                await event.answer("❌ You must set a Security PIN first!", alert=True)
                return
                
            user_states[chat_id] = {"step": "waiting_for_wipe_pin", "wipe_type": val}
            await event.edit(
                f"⚠️ **AUTHORIZATION REQUIRED** ⚠️\n\n"
                f"You are about to execute a manual wipe: `{val}`\n\n"
                "Please enter your 4-digit Security PIN to confirm this destructive action.",
                buttons=[[Button.inline("🔙 Cancel", b"menu_deletion")]]
            )
            return

        elif data.startswith("goto_feat:"):
            feat_key = data.split(":", 1)[1].strip().lower()
            await event.answer("Opening feature...")
            await open_feature_in_bot(event, chat_id, feat_key, respond_mode=True)
            return

        elif data == "menu_instructions":
            text, buttons = _get_instructions_menu()
            await event.edit(text, buttons=buttons)
            return

        elif data == "inst_connect":
            text = (
                "📲 **Step 1: Connect Your Telegram Account**\n\n"
                "Before WP Relay can copy posts for you, connect your Telegram account safely:\n\n"
                "**Pick any of these 3 easy ways:**\n"
                "1. **Phone Number & Code:** Tap **🔑 Connect Account**, enter your `API ID` & `API Hash` from my.telegram.org (one-time setup), then type your phone number + the login code Telegram sends you.\n"
                "2. **Scan QR Code (Fastest):** Choose **QR Code**, then on your phone open Telegram > `Settings > Devices > Link Desktop Device` and scan the code.\n"
                "3. **Manual Session:** Tap **🛠️ Manual Session Login** if you already saved a session text earlier.\n\n"
                "When connected, you'll see 🟢 **Connected**. Tap **🔌 Disconnect** anytime to stop."
            )
            buttons = [
                [Button.inline("🔑 Connect Account", b"connect_account")],
                [Button.inline("🔙 Back to Guide", b"menu_instructions")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "inst_channels":
            text = (
                "🎯 **Step 2: Pick Which Channels to Copy From & Post To**\n\n"
                "**Sources** = channels you want to copy posts FROM.\n"
                "**Targets** = your own channels/groups where copied posts go TO.\n\n"
                "**Easiest Way (Takes 5 Seconds):**\n"
                "1. Tap **📌 Sources** (`/sources`) or **🎯 Targets** (`/targets`).\n"
                "2. Just **forward any message** from that channel to this bot — forwarding once adds it, forwarding again removes it!\n"
                "3. **If the channel blocks forwarding:** Copy any post link like `https://t.me/c/123456/78` and paste it here, or send `@channelusername`.\n"
                "4. Reply `CLEAR` anytime to wipe your list."
            )
            buttons = [
                [Button.inline("📌 Open Sources", b"menu_sources"), Button.inline("🎯 Open Targets", b"menu_targets")],
                [Button.inline("🔙 Back to Guide", b"menu_instructions")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "inst_modify":
            text = (
                "🔗 **Step 3: Change Links (Even 2 Different Links!), Words, Photos & Buttons**\n\n"
                "Before posting to your channel, WP Relay swaps the original branding to yours:\n\n"
                "**1. When a post has TWO DIFFERENT links (No Mix-Ups!):**\n"
                "Suppose a post has link A (`site1.com`) and link B (`site2.com`), and you want EACH to become its own link:\n"
                "• **Easiest Way — Specific Rules:** Tap **Links** (`/links`) and send:\n"
                "  `RULE=site1.com -> https://your-link-1.com`\n"
                "  `RULE=site2.com -> https://your-link-2.com`\n"
                "  *(Want one left alone? Send `RULE=site2.com -> KEEP`)*\n"
                "• **By Order (1st Link, 2nd Link):** Send:\n"
                "  `LINK=https://your-link-1.com | https://your-link-2.com`\n"
                "• **Keep other links untouched:** Send `LINK=CLEAR` so only your Specific Rules change.\n\n"
                "**2. Other Edits You Can Turn On:**\n"
                "• **Word Swapper (`/words`):** Automatically replace competitor names or promo codes.\n"
                "• **@Usernames (`/links`):** Send `USER=@yourname` to change every `@mention` to yours.\n"
                "• **Never Touch Certain Links:** Send `EXCLUDE=gift, bonus`.\n"
                "• **Photo / Video (`/image`, `/video`):** Swap photos or videos with your own banner/video.\n"
                "• **Mines Signal Pool (`/signals`):** Upload multiple winning Mines boards — when a Mines signal arrives, the bot swaps its photo from your uploaded pool.\n"
                "• **Buttons (`/cta` PRO):** Add clickable buttons (like `Join Now`) under every post."
            )
            buttons = [
                [Button.inline("🔗 Open Link Rules", b"menu_links"), Button.inline("📝 Open Word Swapper", b"menu_words")],
                [Button.inline("🔙 Back to Guide", b"menu_instructions")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "inst_auto":
            text = (
                "🚀 **Step 4: Space Out Posts & Night Quiet Hours [PRO]**\n\n"
                "Stop 20 posts from flooding your channel at once:\n\n"
                "• **🕒 Drip Posting (`/drip`):** Holds new posts and shares them one-by-one at your chosen speed (`30s`, `1m`, `5m`, `30m`, `1h`, or custom seconds).\n"
                "• **💤 Sleep Mode (`/sleep`):** Pick quiet night hours when you don't want posts (e.g. `22:00 - 08:00 - 1` for UTC+1). Posts sent at night wait safely in line until morning.\n"
                "• **📥 Check Waiting Posts:** Open **Auto-Posting Suite -> View Queue** anytime to post everything right away or clear the line."
            )
            buttons = [
                [Button.inline("🕒 Open Drip Posting", b"menu_drip_posting"), Button.inline("💤 Open Sleep Mode", b"menu_sleep")],
                [Button.inline("🔙 Back to Guide", b"menu_instructions")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "inst_deletion":
            text = (
                "🗑️ **Step 5: Auto-Delete & Security PIN [PRO]**\n\n"
                "Keep your channel tidy automatically (`/deletion`):\n\n"
                "• **🪞 Mirror Delete:** If the original channel deletes a post, WP Relay deletes it from your channel too.\n"
                "• **⏱️ Keep Only Latest Posts:** Enter a number like `50` so when post #51 arrives, the oldest post is automatically removed (`0` = keep all).\n"
                "• **🔐 4-Digit Safety PIN:** Set a 4-digit PIN once so you can safely tap **Wipe Last 10**, **Wipe Last 50**, or **Wipe Today** when cleaning up."
            )
            buttons = [
                [Button.inline("🗑️ Open Deletion Suite", b"menu_deletion")],
                [Button.inline("🔙 Back to Guide", b"menu_instructions")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data == "inst_advanced":
            text = (
                "⚙️ **Step 6: Safety Switches & Quick Bot Shortcuts**\n\n"
                "• **⏱ Anti-Ban Delay (`/settings` PRO):** Waits a short random 1–3 minutes before posting so your Telegram account looks natural and stays safe.\n"
                "• **💵 Hide or Replace Account Info (`/payment`, `/settings`):** Automatically removes multi-line bank accounts & crypto wallets — or swaps them directly with your own details!\n"
                "• **🎙 Skip Voice Notes (`/settings` PRO):** Ignores incoming audio/voice messages.\n"
                "• **🚫 Works on Locked Channels:** Can copy posts even if saving/forwarding is turned off (up to 25MB).\n"
                "• **📤 Copy One Post Manually:** Whenever you aren't inside a menu, just forward any message (or paste its `t.me/...` link) to grab its text and media.\n\n"
                "**Quick Bot Shortcuts (Just Type Any):**\n"
                "`/links` `/signals` `/payment` `/words` `/sources` `/targets` `/profiles` `/cta` `/image` `/video` `/drip` `/sleep` `/deletion` `/settings` `/guide`\n"
                "*(Tip: In any Telegram chat, type `@wprelaybot pause` or `@wprelaybot resume` to pause or resume!)*"
            )
            buttons = [
                [Button.inline("⚙️ Open Settings", b"menu_settings")],
                [Button.inline("🔙 Back to Guide", b"menu_instructions")]
            ]
            await event.edit(text, buttons=buttons)
            return

        elif data in ("menu_payment", "payment_mode_strip", "payment_mode_replace", "payment_mode_off", "payment_clear_rep"):
            toggles = get_feature_toggles() or {}
            if not toggles.get("payment_strip_unlocked", True) and not is_admin(chat_id):
                await event.answer("🔒 Account Strip & Replace is currently locked by the Admin.", alert=True)
                return
            user_data = _get_prof(chat_id)
            if data == "payment_mode_strip":
                user_data["strip_payment_details"] = True
                user_data["payment_details_mode"] = "strip"
                _save_prof(chat_id, user_data)
                await event.answer("🧹 Smart Strip mode activated!", alert=True)
            elif data == "payment_mode_replace":
                if not str(user_data.get("payment_replacement_text") or "").strip():
                    user_states[chat_id] = "waiting_for_payment_replace"
                    await event.answer("Reply with your replacement account details first!", alert=True)
                else:
                    user_data["strip_payment_details"] = True
                    user_data["payment_details_mode"] = "replace"
                    _save_prof(chat_id, user_data)
                    await event.answer("🔄 Replace Account Details activated!", alert=True)
            elif data == "payment_mode_off":
                user_data["strip_payment_details"] = False
                _save_prof(chat_id, user_data)
                await event.answer("🔴 Account Details protection turned OFF.", alert=True)
            elif data == "payment_clear_rep":
                user_data["payment_replacement_text"] = ""
                user_data["payment_details_mode"] = "strip"
                _save_prof(chat_id, user_data)
                await event.answer("🗑 Saved replacement text cleared.", alert=True)
            user_states[chat_id] = "waiting_for_payment_replace"
            txt, btns = _format_payment_menu(user_data)
            await event.edit(txt, buttons=btns)
            return

        elif data in ("menu_settings", "toggle_smart_delay", "toggle_anti_payment", "toggle_skip_voice"):
            user_data = _get_prof(chat_id)
            toggles = get_feature_toggles() or {}
            
            if data == "toggle_smart_delay":
                if not toggles.get("smart_delay_unlocked", True) and not is_admin(chat_id):
                    await event.answer("🔒 Smart Delay is currently locked by the Admin.", alert=True)
                    return
                user_data["smart_delay_enabled"] = not user_data.get("smart_delay_enabled", False)
                _save_prof(chat_id, user_data)
                status = "✅ ON" if user_data["smart_delay_enabled"] else "❌ OFF"
                await event.answer(f"Smart Delay turned {status}!", alert=True)
                
            elif data == "toggle_anti_payment":
                if not toggles.get("payment_strip_unlocked", True) and not is_admin(chat_id):
                    await event.answer("🔒 Account Strip & Replace is currently locked by the Admin.", alert=True)
                    return
                user_data["strip_payment_details"] = not user_data.get("strip_payment_details", False)
                _save_prof(chat_id, user_data)
                status = "✅ ON" if user_data["strip_payment_details"] else "❌ OFF"
                await event.answer(f"Account Strip / Replace turned {status}!", alert=True)
                
            elif data == "toggle_skip_voice":
                if not toggles.get("voice_filter_unlocked", True) and not is_admin(chat_id):
                    await event.answer("🔒 Voice Filter is currently locked by the Admin.", alert=True)
                    return
                user_data["disable_voicenotes"] = not user_data.get("disable_voicenotes", False)
                _save_prof(chat_id, user_data)
                status = "✅ ON" if user_data["disable_voicenotes"] else "❌ OFF"
                await event.answer(f"Skip Voice Notes turned {status}!", alert=True)
                
            delay_enabled = user_data.get("smart_delay_enabled", False)
            strip_enabled = user_data.get("strip_payment_details", False)
            pay_mode = str(user_data.get("payment_details_mode") or "strip").lower()
            pay_rep = bool(str(user_data.get("payment_replacement_text") or "").strip())
            voice_enabled = user_data.get("disable_voicenotes", False)
            
            d_status = "✅ ON" if delay_enabled else "❌ OFF"
            s_status = "❌ OFF" if not strip_enabled else ("🔄 REPLACE" if (pay_mode == "replace" and pay_rep) else "🧹 STRIP ON")
            v_status = "✅ ON" if voice_enabled else "❌ OFF"
            
            text = (
                "⚙️ **Advanced Settings Panel**\n\n"
                "**1. Smart Delay (Anti-Ban)**\n"
                "If enabled, the bot will wait 1 to 3 minutes before forwarding, making it look like a real human.\n"
                f"Current Status: {d_status}\n\n"
                "**2. Account Details (Smart Strip & Replace)**\n"
                "If enabled, automatically strips multi-line bank accounts & crypto wallets — or replaces them with your own details.\n"
                f"Current Mode: {s_status}\n\n"
                "**3. Skip Audio & Voice Notes**\n"
                "If enabled, the bot will drop any music files or voice notes instead of forwarding them.\n"
                f"Current Status: {v_status}"
            )
            
            buttons = [
                [Button.inline(f"Smart Delay [PRO 💎]: {d_status}", b"toggle_smart_delay")],
                [Button.inline(f"Account Stripper: {s_status}", b"toggle_anti_payment")],
                [Button.inline("💵 Replace / Edit Account Details", b"menu_payment")],
                [Button.inline(f"Skip Audio/Voice [PRO 💎]: {v_status}", b"toggle_skip_voice")],
                [Button.inline("🔙 Back", b"back")]
            ]
            await event.edit(text, buttons=buttons)
            return
        # -----------------------------------------------------
        # CONNECT / DISCONNECT ACCOUNT LOGIC
        # -----------------------------------------------------
        elif data == "connect_account":
            user_states[chat_id] = {"step": "waiting_for_api_id"}
            await event.edit(
                "🔑 **Connect Your Telegram Account**\n\n"
                "To forward messages, we need to securely connect your account. First, we need your `API_ID`.\n\n"
                "Please reply with your `API_ID` (numbers only).\n*(You can get this from my.telegram.org)*",
                buttons=[[Button.inline("🔙 Cancel", b"back")]]
            )
            return
            
        elif data == "login_phone":
            user_states[chat_id]["step"] = "waiting_for_phone"
            await event.edit(
                "Perfect. Now reply with your **Phone Number** (including the country code, e.g., `+1234567890`).", 
                buttons=[[Button.inline("🔙 Cancel", b"back")]]
            )
            return
            
        elif data == "login_qr":
            state = user_states.get(chat_id)
            if not state or "api_id" not in state:
                await event.answer("❌ Session expired. Please start over.", alert=True)
                return
                
            user_states[chat_id]["step"] = "waiting_for_qr"
            await event.edit("⏳ Generating QR code, please wait...")
            
            import qrcode
            import io
            
            try:
                tmp_client = TelegramClient(StringSession(), state["api_id"], state["api_hash"])
                await tmp_client.connect()
                qr_login = await tmp_client.qr_login()
                
                # generate qr image
                img = qrcode.make(qr_login.url)
                bio = io.BytesIO()
                bio.name = 'qr.png'
                img.save(bio, 'PNG')
                bio.seek(0)
                
                msg = await event.respond(
                    "📱 **Scan this QR Code**\n\n"
                    "1. Open Telegram on your phone\n"
                    "2. Go to **Settings** > **Devices**\n"
                    "3. Tap **Link Desktop Device** and scan this code.",
                    file=bio,
                    buttons=[[Button.inline("🔙 Cancel", b"back")]]
                )
                
                # We can't wait here because it blocks the callback loop. 
                # We'll spawn an asyncio task.
                asyncio.create_task(wait_for_qr_login_task(chat_id, tmp_client, qr_login, msg, state["api_id"], state["api_hash"]))
                
            except Exception as e:
                await event.respond(f"❌ Failed to generate QR: {e}")
            return
            
        elif data == "manual_session":
            user_states[chat_id] = {"step": "waiting_for_manual_session"}
            await event.edit(
                "🛠️ **Manual Session Login**\n\n"
                "If Telegram is blocking SMS/App codes from this server, you can generate a session locally on your own PC and paste it here.\n\n"
                "Please reply with your `StringSession` (the long block of letters/numbers).",
                buttons=[[Button.inline("🔙 Cancel", b"back")]]
            )
            return
            
        elif data == "disconnect_account":
            user_data = get_user_data(chat_id)
            user_data["session_string"] = ""
            user_data["api_id"] = ""
            user_data["api_hash"] = ""
            save_user_data(chat_id, user_data)
            await event.edit("🔌 **Account Disconnected!**\n\nYour forwarding engine has been stopped.", buttons=get_main_keyboard(chat_id))
            return
            
        elif data == "resend_code":
            session_data = login_sessions.get(chat_id)
            if not session_data:
                await event.answer("❌ Session expired. Please start over.", alert=True)
                return
                
            tmp_client = session_data["client"]
            phone = session_data["phone"]
            
            try:
                res = await tmp_client.send_code_request(phone)
                session_data["phone_code_hash"] = res.phone_code_hash
                login_sessions[chat_id] = session_data
                
                delivery_method = str(type(res.type).__name__)
                where = "your Telegram App"
                if "Sms" in delivery_method:
                    where = "an SMS text message"
                elif "Call" in delivery_method:
                    where = "a Phone Call"
                    
                await event.respond(f"✅ Code resent via {where}!")
            except Exception as e:
                await event.respond(f"❌ Failed to resend: {e}")
            return

        # -----------------------------------------------------
        # CONFIGURATION MENUS
        # -----------------------------------------------------
        root_cfg = get_user_data(chat_id)
        if not root_cfg.get('session_string') and data.startswith("menu_"):
            await event.answer("⚠️ You must connect your account first!", alert=True)
            return
        user_data = get_profile_view(root_cfg, _eff_profile_id(chat_id, root_cfg))

        if data == "menu_sources":
            user_states[chat_id] = "waiting_for_sources"
            current = ", ".join(user_data.get('sources', []))
            await event.edit(
                f"**📌 Edit Sources**\n\nCurrent Sources:\n`{current}`\n\n"
                "👉 **How to add or remove a source:**\n"
                "Simply **Forward any message** from the channel to me here!\n"
                "*(Forwarding a channel that is already in your list will remove it.)*\n"
                "*(Or manually reply with a `@username`, `-100` ID, or a private post link like `https://t.me/c/1234...`)*\n\n"
                "Send /cancel to go back, or type CLEAR to remove all.",
                buttons=[[Button.inline("🔙 Back", b"back")]]
            )
            
        elif data == "menu_targets":
            user_states[chat_id] = "waiting_for_targets"
            current = ", ".join(user_data.get('targets', []))
            await event.edit(
                f"**🎯 Edit Targets**\n\nCurrent Targets:\n`{current}`\n\n"
                "👉 **How to add or remove a target:**\n"
                "Simply **Forward any message** from the channel to me here!\n"
                "*(Forwarding a channel that is already in your list will remove it.)*\n"
                "*(Or manually reply with a list of `@username`, `-100` IDs, or `https://t.me/c/...` links)*\n\n"
                "Send /cancel to go back, or type CLEAR to remove all.",
                buttons=[[Button.inline("🔙 Back", b"back")]]
            )
            
        elif data == "menu_words":
            toggles = get_feature_toggles() or {}
            if not toggles.get("word_swap_unlocked", True) and not is_admin(chat_id):
                await event.answer("🔒 Word Swapper is currently locked by the Admin.", alert=True)
                return
            swaps = user_data.get("text_swaps", {})
            msg = "**✏️ Word Swapper**\n\nCurrent Swaps:\n"
            if not swaps:
                msg += "*(No words are currently being swapped)*\n"
            for old, new in swaps.items():
                msg += f"• `{old}` ➡️ `{new}`\n"
            user_states[chat_id] = {"step": "waiting_for_old_word"}
            msg += "\n**What word or phrase do you want to FIND in the incoming messages?**"
            await event.edit(msg, buttons=[[Button.inline("🔙 Back", b"back_modifications")]])
    
        elif data == "menu_links":
            toggles = get_feature_toggles() or {}
            if not toggles.get("link_rules_unlocked", True) and not is_admin(chat_id):
                await event.answer("🔒 Links & Branding is currently locked by the Admin.", alert=True)
                return
            user_states[chat_id] = "waiting_for_link"
            await event.edit(
                _format_links_menu_text(user_data),
                buttons=[[Button.inline("🔙 Back", b"back_modifications")]]
            )
            
        elif data == "menu_cta":
            if not is_pro(chat_id):
                await event.answer("💎 This is a PRO feature. Contact admin to upgrade.", alert=True)
                return
            toggles = get_feature_toggles()
            if not toggles.get("cta_buttons_unlocked", True):
                await event.answer("🔒 This feature is currently locked by the Admin.", alert=True)
                return
                
            user_data = _get_prof(chat_id)
            btns = user_data.get("cta_buttons", [])
            
            msg = "🧲 **Call-to-Action Buttons [PRO]**\n\n"
            if not btns:
                msg += "You have no CTA buttons attached. The bot will automatically append these buttons to the bottom of every forwarded message!"
            else:
                msg += "Current active CTA buttons:\n\n"
                for i, b in enumerate(btns):
                    msg += f"{i+1}. `{b['text']}` -> {b['url']}\n"
                    
            msg += "\n\nClick below to Add or Clear all buttons."
            buttons = [
                [Button.inline("➕ Add Button", b"cta_add"), Button.inline("🗑 Clear All", b"cta_clear")],
                [Button.inline("🔙 Back", b"menu_modifications")]
            ]
            await event.edit(msg, buttons=buttons)
            
        elif data == "cta_add":
            user_states[chat_id] = "waiting_for_cta_add"
            await event.edit(
                "➕ **Add CTA Button**\n\n"
                "Send me the button text and URL separated by a pipe `|`.\n"
                "Example:\n`🎁 CLAIM BONUS | https://example.com/bonus`",
                buttons=[[Button.inline("🔙 Cancel", b"menu_cta")]]
            )
            
        elif data == "cta_clear":
            user_data = _get_prof(chat_id)
            user_data["cta_buttons"] = []
            _save_prof(chat_id, user_data)
            await event.answer("🗑 All buttons cleared!", alert=True)
            # Re-render menu
            btns = user_data.get("cta_buttons", [])
            msg = "🧲 **Call-to-Action Buttons [PRO]**\n\nYou have no CTA buttons attached."
            buttons = [
                [Button.inline("➕ Add Button", b"cta_add"), Button.inline("🗑 Clear All", b"cta_clear")],
                [Button.inline("🔙 Back", b"menu_modifications")]
            ]
            await event.edit(msg, buttons=buttons)

        elif data == "menu_video":
            toggles = get_feature_toggles()
            if not toggles.get("video_swap_unlocked", True) and not is_admin(chat_id):
                await event.answer("This feature is currently locked by the Admin.", alert=True)
                return
            if not is_pro(chat_id):
                await event.answer("PRO Feature only!", alert=True)
                return
            user_states[chat_id] = "waiting_for_video"
            current_url = user_data.get("video_swap_url", "")
            current_path = user_data.get("video_swap_path", "")
            is_enabled = user_data.get("video_override_enabled", True)
            
            status = "None"
            if current_path:
                status = "Custom Video Uploaded"
            elif current_url:
                status = current_url
                
            toggle_btn = " \U0001f534 Turn OFF" if is_enabled else " \U0001f7e2 Turn ON"
            
            await event.edit(
                f"\U0001f3a5 **Video Swapper [PRO]**\n\n"
                f"When the bot forwards a message that contains a video, it will replace their video with your custom video.\n\n"
                f"**Current Override:** {status}\n"
                f"**Status:** {'Active' if is_enabled else 'Inactive'}\n\n"
                f"Send me a **Video File** to use as the override, or send me a direct **Video URL**.\n"
                f"*(Send /cancel to abort or type CLEAR to remove current)*",
                buttons=[[Button.inline(toggle_btn, b"toggle_video_override")], [Button.inline(" Back", b"back_modifications")]]
            )
            
        elif data == "toggle_video_override":
            is_enabled = user_data.get("video_override_enabled", True)
            user_data["video_override_enabled"] = not is_enabled
            _save_prof(chat_id, user_data)
            
            new_status = not is_enabled
            current_url = user_data.get("video_swap_url", "")
            current_path = user_data.get("video_swap_path", "")
            status = "None"
            if current_path:
                status = "Custom Video Uploaded"
            elif current_url:
                status = current_url
                
            toggle_btn = " \U0001f534 Turn OFF" if new_status else " \U0001f7e2 Turn ON"
            
            await event.edit(
                f"\U0001f3a5 **Video Swapper [PRO]**\n\n"
                f"When the bot forwards a message that contains a video, it will replace their video with your custom video.\n\n"
                f"**Current Override:** {status}\n"
                f"**Status:** {'Active' if new_status else 'Inactive'}\n\n"
                f"Send me a **Video File** to use as the override, or send me a direct **Video URL**.\n"
                f"*(Send /cancel to abort or type CLEAR to remove current)*",
                buttons=[[Button.inline(toggle_btn, b"toggle_video_override")], [Button.inline(" Back", b"back_modifications")]]
            )
            return

        elif data == "menu_image":
            toggles = get_feature_toggles() or {}
            if not toggles.get("image_swap_unlocked", True) and not is_admin(chat_id):
                await event.answer("🔒 Photo Override is currently locked by the Admin.", alert=True)
                return
            user_states[chat_id] = "waiting_for_image"
            current_url = user_data.get("image_swap_url", "")
            current_path = user_data.get("image_swap_path", "")
            is_enabled = user_data.get("image_override_enabled", True)
            
            status = "None"
            if current_path:
                status = "Custom Photo Uploaded"
            elif current_url:
                status = current_url
                
            toggle_btn = "🔴 Turn OFF" if is_enabled else "🟢 Turn ON"
            
            await event.edit(
                f"**🖼 Image Branding**\n\n"
                f"📸 **Image Overwrite:** `{status}`\nStatus: {'**ENABLED**' if is_enabled else '**DISABLED**'}\n\n"
                "👉 **How to set a global overwrite image:**\n"
                "Simply **Send a Photo** to the bot right now!\n"
                "*(Or manually reply with a direct image URL, or type `CLEAR` to remove it)*\n\n"
                "---\n"
                "🤖 **AI Watermark Tools (Pro)**\n"
                "Automatically hunt and remove/replace competitor text on images!",
                buttons=[
                    [Button.inline(toggle_btn, b"toggle_image")],
                    [Button.inline("🪄 AI Watermark Remover [PRO 💎]", b"ai_watermark_remover")],
                    [Button.inline("✍️ AI Watermark Replacer [PRO 💎]", b"ai_watermark_replacer")],
                    [Button.inline("🔙 Back", b"back_modifications")]
                ]
            )

        elif data == "menu_signals":
            toggles = get_feature_toggles() or {}
            if not toggles.get("signal_images_unlocked", True) and not is_admin(chat_id):
                await event.answer("🔒 Mines Signal Images is currently locked by the Admin.", alert=True)
                return
            user_states[chat_id] = "waiting_for_signal_images"
            txt, btns = _format_signals_menu(user_data)
            await event.edit(txt, buttons=btns)
            return

        elif data == "toggle_signals":
            user_data["signal_image_enabled"] = not user_data.get("signal_image_enabled", False)
            _save_prof(chat_id, user_data)
            user_states[chat_id] = "waiting_for_signal_images"
            txt, btns = _format_signals_menu(user_data)
            await event.edit(txt, buttons=btns)
            return

        elif data == "toggle_signal_mode":
            cur_mode = str(user_data.get("signal_image_mode") or "random").strip().lower()
            user_data["signal_image_mode"] = "sequence" if cur_mode != "sequence" else "random"
            _save_prof(chat_id, user_data)
            user_states[chat_id] = "waiting_for_signal_images"
            txt, btns = _format_signals_menu(user_data)
            await event.edit(txt, buttons=btns)
            return

        elif data == "clear_signal_images":
            from database_manager import delete_signal_image_blob
            for item in (user_data.get("signal_images") or []):
                delete_signal_image_blob(chat_id, item)
            user_data["signal_images"] = []
            user_data["signal_image_enabled"] = False
            _save_prof(chat_id, user_data)
            user_states[chat_id] = "waiting_for_signal_images"
            txt, btns = _format_signals_menu(user_data)
            await event.edit(txt, buttons=btns)
            return
            
        elif data == "ai_watermark_remover":
            await event.answer(" Locked! This feature is temporarily disabled for all users (including Admin) to conserve server bandwidth.", alert=True)
            return
            user_states[chat_id] = "waiting_for_watermark_remove"
            await event.edit(
                "🪄 **AI Watermark Remover**\n\n"
                "The AI will scan incoming images, find the text you specify, and automatically blend it out to remove it.\n\n"
                "**What text should the AI hunt for?**\n"
                "*(e.g., `Earn with Nazzy`)*\n\n"
                "Reply with the text, or type `CLEAR` to disable.",
                buttons=[[Button.inline("🔙 Cancel", b"menu_image")]]
            )
            return

        elif data == "ai_watermark_replacer":
            await event.answer(" Locked! This feature is temporarily disabled for all users (including Admin) to conserve server bandwidth.", alert=True)
            return
            user_states[chat_id] = "waiting_for_watermark_replace"
            await event.edit(
                "✍️ **AI Watermark Replacer**\n\n"
                "The AI will scan incoming images, find a competitor's text, and overwrite it with YOUR text!\n\n"
                "**Reply in this format:**\n"
                "`OldText | NewText`\n\n"
                "*(e.g., `Earn with Nazzy | Earn with WP Relay`)*\n\n"
                "Reply with the text, or type `CLEAR` to disable.",
                buttons=[[Button.inline("🔙 Cancel", b"menu_image")]]
            )
            return

        elif data == "toggle_image":
            is_enabled = user_data.get("image_override_enabled", True)
            user_data["image_override_enabled"] = not is_enabled
            _save_prof(chat_id, user_data)
            
            current_url = user_data.get("image_swap_url", "")
            current_path = user_data.get("image_swap_path", "")
            new_status = not is_enabled
            
            status = "None"
            if current_path:
                status = "Custom Photo Uploaded"
            elif current_url:
                status = current_url
                
            toggle_btn = "🔴 Turn OFF" if new_status else "🟢 Turn ON"
            
            await event.edit(
                f"**🖼 Image Branding**\n\nCurrent Image: `{status}`\nStatus: {'**ENABLED**' if new_status else '**DISABLED**'}\n\n"
                "👉 **How to set a global image:**\n"
                "Simply **Send a Photo** to the bot right now!\n"
                "*(Or manually reply with a direct image URL, or type `CLEAR` to remove it)*",
                buttons=[
                    [Button.inline(toggle_btn, b"toggle_image")],
                    [Button.inline("🔙 Back", b"back")]
                ]
            )
            
        # -----------------------------------------------------
        # ADMIN PANEL
        # -----------------------------------------------------
        elif data == "admin_panel" and is_admin(chat_id):
            user_states[chat_id] = None
            tenants = get_tenants()
            msg = f"👑 **Admin Panel**\n\nTotal Tenants: {len(tenants)}\n\nSelect an action:"
            buttons = [
                [Button.inline("💎 Manage PRO Users", b"admin_manage_pro")],
                [Button.inline("➕ Add Tenant", b"admin_add"), Button.inline("➖ Remove Tenant", b"admin_remove")],
                [Button.inline("👥 View Tenants", b"admin_view"), Button.inline("📊 Analytics", b"admin_analytics")],
                [Button.inline("⚙️ Feature Toggles", b"admin_features"), Button.inline("✨ What's New Modal", b"admin_whats_new_info")],
                [Button.inline("📢 Broadcast", b"admin_broadcast"), Button.inline("✨ AI Generate", b"admin_ai_broadcast")],
                [Button.inline("🔙 Back to Dashboard", b"back")]
            ]
            await event.edit(msg, buttons=buttons)

        elif data in ("admin_whats_new_info", "admin_wn_disable") and is_admin(chat_id):
            from database_manager import get_whats_new, save_whats_new
            wn = get_whats_new()
            if data == "admin_wn_disable" and wn:
                wn["active"] = False
                wn = save_whats_new(wn)
                await event.answer("What's New modal disabled!", alert=True)
            status_str = "🟢 ACTIVE LIVE" if (wn and wn.get("active")) else "⚫ HIDDEN"
            title_str = wn.get("title") or "(none)"
            feat_str = wn.get("feature_label") or wn.get("feature_key") or "links"
            msg_preview = wn.get("message") or "(no message set)"
            await event.edit(
                f"✨ **Mini App What's New Modal**\n\n"
                f"**Status:** {status_str}\n"
                f"**Headline:** `{title_str}`\n"
                f"**Go Target Feature:** `{feat_str}`\n\n"
                f"**Message:**\n{msg_preview}\n\n"
                f"👉 Open **Admin Control Center -> What's New** in the Mini App to choose a feature, edit text, and optionally broadcast to Bot & Channel.",
                buttons=[
                    [Button.inline("🛑 Disable Modal Now", b"admin_wn_disable")],
                    [Button.inline("🔙 Back", b"admin_panel")]
                ]
            )
            return
            
        elif data == "admin_analytics" and is_admin(chat_id):
            import datetime
            stats_file = 'database/stats.json'
            stats = {"total": 0, "today": 0, "date": str(datetime.date.today())}
            
            if os.path.exists(stats_file):
                try:
                    with open(stats_file, 'r') as f:
                        stats = json.load(f)
                except:
                    pass
                    
            if stats.get("date") != str(datetime.date.today()):
                stats["today"] = 0
                
            tenants = get_tenants()
            pro_count = 0
            for t in tenants:
                if get_user_data(t).get("is_pro", False) or is_admin(t):
                    pro_count += 1
            free_count = len(tenants) - pro_count
            
            msg = (
                "📊 **WP Relay Analytics Dashboard**\n\n"
                f"👥 **Total Tenants:** `{len(tenants)}`\n"
                f"💎 **Total PRO Users:** `{pro_count}`\n"
                f"🟢 **Total FREE Users:** `{free_count}`\n\n"
                f"📈 **Total Messages Forwarded:** `{stats['total']}`\n"
                f"🔥 **Messages Forwarded Today:** `{stats['today']}`\n"
            )
            await event.edit(msg, buttons=[[Button.inline("🔙 Back", b"admin_panel")]])

        elif data == "admin_features" and is_admin(chat_id):
            toggles = get_feature_toggles() or {}
            msg, btns = _build_admin_features_panel(toggles)
            await event.edit(msg, buttons=btns)

        elif (data.startswith("toggle_admin_feat:") or data.startswith("toggle_admin_")) and is_admin(chat_id):
            toggles = get_feature_toggles() or {}
            if data.startswith("toggle_admin_feat:"):
                feat_key = data.split(":", 1)[1].strip()
                default_val = next((d for k, _, d, _ in _ADMIN_FEATURE_TOGGLE_DEFS if k == feat_key), False)
                toggles[feat_key] = not bool(toggles.get(feat_key, default_val))
            else:
                legacy_match = next(((k, d) for k, _, d, leg in _ADMIN_FEATURE_TOGGLE_DEFS if leg == data), None)
                if legacy_match:
                    feat_key, default_val = legacy_match
                    toggles[feat_key] = not bool(toggles.get(feat_key, default_val))
            save_feature_toggles(toggles)
            msg, btns = _build_admin_features_panel(toggles)
            await event.edit(msg, buttons=btns)

        elif data == "admin_ai_broadcast" and is_admin(chat_id):
            if not os.getenv('GEMINI_API_KEY'):
                await event.answer("API Key not found in environment.", alert=True)
                return
            await event.edit(
                "**AI Broadcast Assistant**\n\n"
                "Choose a broadcast action below:\n\n"
                "• **1-Click Reconnect Alert** -> Writes a clear reconnect notice and targets the 3 disconnected tenants.\n"
                "• **Promote Another Bot** -> Introduces another bot (e.g. WP Studio) with a direct clickable button.\n"
                "• **Custom AI Prompt** -> Prompt Gemini with your custom instructions.\n",
                buttons=[
                    [Button.inline("1-Click Reconnect Alert (3 Tenants)", b"ai_quick_reconnect_3")],
                    [Button.inline("Promote Another Bot (AI)", b"ai_promote_bot_mode")],
                    [Button.inline("Custom AI Prompt", b"ai_prompt_mode")],
                    [Button.inline("Back to Admin Panel", b"admin_panel")]
                ]
            )

        elif data == "ai_promote_bot_mode" and is_admin(chat_id):
            user_states[chat_id] = {"step": "waiting_for_promo_bot_handle"}
            await event.edit(
                "**Promote Another Bot**\n\n"
                "Send the bot `@username` or `https://t.me/...` link you want to share with tenants.\n\n"
                "Example: `@wpstudiobot` or `https://t.me/wpstudiobot`\n"
                "Send /cancel to abort.",
                buttons=[[Button.inline("Cancel", b"admin_panel")]]
            )

        elif data == "ai_prompt_mode" and is_admin(chat_id):
            user_states[chat_id] = "waiting_for_ai_prompt"
            await event.edit(
                "**AI Broadcast Generator**\n\n"
                "What announcement or notice do you want to generate?\n"
                "(e.g., 'tell tenants our server is upgraded with lower latency')\n\n"
                "Send /cancel to abort.",
                buttons=[[Button.inline("Cancel", b"admin_panel")]]
            )

        elif data == "ai_quick_reconnect_3" and is_admin(chat_id):
            await event.edit("Generating service reconnect notice with Gemini...")
            try:
                from google import genai
                client = genai.Client(api_key=os.getenv('GEMINI_API_KEY'))
                prompt = (
                    "You are an assistant for a Telegram forwarder service. "
                    "Write a clear, direct, and reassuring service alert to tenants. "
                    "Explain that due to an IP and server security upgrade, Telegram paused message routing until they reconnect their session. "
                    "Assure them that all their rules, swaps, channels, and settings are 100% saved and safe. "
                    "Instruct them to tap the Reconnect button below or open @wprelaybot to log in again so message forwarding resumes right away. "
                    "Use simple, plain English words only. No big or complicated words. "
                    "Format using clean Telegram HTML with <b> and <code> tags and bullet points. "
                    "IMPORTANT: Do NOT use any emojis whatsoever. Zero emojis. Output ONLY the message text itself."
                )
                response = None
                for m in ['gemini-2.5-flash', 'gemini-3.5-flash', 'gemini-1.5-flash']:
                    try:
                        resp = client.models.generate_content(model=m, contents=prompt)
                        if resp and resp.text:
                            response = resp
                            break
                    except Exception:
                        pass

                if not response or not response.text:
                    gen_text = (
                        "<b>Service Notice: One-Time Session Reconnect Required</b>\n\n"
                        "Our servers were upgraded to new dedicated infrastructure for enhanced reliability. "
                        "Because our server IP address changed, Telegram temporarily suspended active sessions as a security precaution.\n\n"
                        "<b>Current Status:</b>\n"
                        "• All your channel sources and targets are completely safe\n"
                        "• All your text swaps, filters, and settings are preserved\n"
                        "• Message forwarding is paused until you reconnect\n\n"
                        "Please tap the <b>Reconnect Telegram</b> button below or send /start to @wprelaybot to log in. "
                        "Forwarding will resume immediately upon login."
                    )
                else:
                    import re
                    gen_text = re.sub(r'[\U00010000-\U0010ffff]', '', response.text).strip()

                target_uids = ["7531221514", "7600806544", "8094046191"]
                user_states[chat_id] = {
                    "step": "waiting_for_ai_approval",
                    "message": gen_text,
                    "targets": target_uids,
                    "btn_text": "Reconnect Telegram",
                    "btn_url": "https://t.me/wprelaybot"
                }

                preview = (
                    "**Generated Broadcast Preview:**\n\n"
                    f"{gen_text}\n\n"
                    "**Action Button:** [Reconnect Telegram] -> https://t.me/wprelaybot\n"
                    f"**Target Recipients (3):** {', '.join(target_uids)}\n\n"
                    "Do you want to send this broadcast now?"
                )
                await event.edit(
                    preview,
                    buttons=[
                        [Button.inline("Approve and Send to 3 Tenants", b"ai_send_targets")],
                        [Button.inline("Regenerate with AI", b"ai_quick_reconnect_3")],
                        [Button.inline("Cancel", b"admin_panel")]
                    ]
                )
            except Exception as e:
                await event.edit(f"Failed to generate: {e}", buttons=[[Button.inline("Back", b"admin_panel")]])
            
        elif data == "admin_broadcast" and is_admin(chat_id):
            user_states[chat_id] = "waiting_for_broadcast"
            await event.edit(
                "📢 **Broadcast Message**\n\n"
                "Send the message (text, photo, or document) you want to broadcast to all your tenants.\n\n"
                "*(Send /cancel to abort)*", 
                buttons=[[Button.inline("🔙 Cancel", b"admin_panel")]]
            )
            
        elif data.startswith("pro_") and is_admin(chat_id):
            state = user_states.get(chat_id)
            if not isinstance(state, dict) or state.get("step") != "waiting_for_pro_duration":
                await event.answer("Session expired.", alert=True)
                return
                
            target_uid = state.get("target_uid")
            t_data = get_user_data(target_uid)
            
            import datetime
            now = datetime.datetime.now()
            
            if data == "pro_revoke":
                t_data["is_pro"] = False
                t_data["pro_paused"] = True
                t_data["pro_expired_at"] = now.isoformat()
                t_data["pro_expiry"] = None
                action = "Revoked (Forwarding Paused)"
                
            elif data == "pro_lifetime":
                t_data["is_pro"] = True
                t_data["pro_paused"] = False
                t_data["pro_expiry"] = None
                t_data.pop("pro_expired_at", None)
                t_data.pop("expiry_notified", None)
                t_data.pop("expiry_warning_24h_notified", None)
                if not t_data.get("pro_since"):
                    t_data["pro_since"] = now.isoformat()
                action = "Granted Lifetime (Unpaused)"
                
            else:
                t_data["is_pro"] = True
                t_data["pro_paused"] = False
                t_data.pop("pro_expired_at", None)
                t_data.pop("expiry_notified", None)
                t_data.pop("expiry_warning_24h_notified", None)
                if not t_data.get("pro_since"):
                    t_data["pro_since"] = now.isoformat()
                months = 1
                if data == "pro_3_months": months = 3
                if data == "pro_6_months": months = 6
                
                expiry_date = now + datetime.timedelta(days=30 * months)
                t_data["pro_expiry"] = expiry_date.isoformat()
                action = f"Granted {months} Month(s) (Expires: {expiry_date.strftime('%Y-%m-%d')}) (Unpaused)"
                
            save_user_data(target_uid, t_data)
            user_states[chat_id] = None
            
            await event.edit(
                f"✅ **Subscription Updated**\n\n👤 User: `{target_uid}`\n⚙️ Action: {action}",
                buttons=[[Button.inline("🔙 Back to Admin", b"admin_panel")]]
            )
            
            # Notify the user
            try:
                await bot.send_message(
                    target_uid, 
                    f"🎉 **Your account has been updated!**\n\nStatus: **PRO Tier**\n{action}" if t_data["is_pro"] else "⚠️ **Your PRO status has been revoked.**"
                )
            except: pass
            
        elif data.startswith("pro_") and is_admin(chat_id):
            state = user_states.get(chat_id)
            if not isinstance(state, dict) or state.get("step") != "waiting_for_pro_duration":
                await event.answer("Session expired.", alert=True)
                return
                
            target_uid = state.get("target_uid")
            t_data = get_user_data(target_uid)
            
            import datetime
            now = datetime.datetime.now()
            
            if data == "pro_revoke":
                t_data["is_pro"] = False
                t_data["pro_paused"] = True
                t_data["pro_expired_at"] = now.isoformat()
                t_data["pro_expiry"] = None
                action = "Revoked (Forwarding Paused)"
                
            elif data == "pro_lifetime":
                t_data["is_pro"] = True
                t_data["pro_paused"] = False
                t_data["pro_expiry"] = None
                t_data.pop("pro_expired_at", None)
                t_data.pop("expiry_notified", None)
                t_data.pop("expiry_warning_24h_notified", None)
                if not t_data.get("pro_since"):
                    t_data["pro_since"] = now.isoformat()
                action = "Granted Lifetime (Unpaused)"
                
            else:
                t_data["is_pro"] = True
                t_data["pro_paused"] = False
                t_data.pop("pro_expired_at", None)
                t_data.pop("expiry_notified", None)
                t_data.pop("expiry_warning_24h_notified", None)
                if not t_data.get("pro_since"):
                    t_data["pro_since"] = now.isoformat()
                months = 1
                if data == "pro_3_months": months = 3
                if data == "pro_6_months": months = 6
                
                expiry_date = now + datetime.timedelta(days=30 * months)
                t_data["pro_expiry"] = expiry_date.isoformat()
                action = f"Granted {months} Month(s) (Expires: {expiry_date.strftime('%Y-%m-%d')}) (Unpaused)"
                
            save_user_data(target_uid, t_data)
            user_states[chat_id] = None
            
            await event.edit(
                f"✅ **Subscription Updated**\n\n👤 User: `{target_uid}`\n⚙️ Action: {action}",
                buttons=[[Button.inline("🔙 Back to Admin", b"admin_panel")]]
            )
            
            try:
                msg = f"🎉 **Your account has been updated!**\n\nStatus: **PRO Tier**\n{action}" if t_data["is_pro"] else "⚠️ **Your PRO status has been revoked.**"
                await bot.send_message(target_uid, msg)
            except: pass
            
        elif data == "admin_manage_pro" and is_admin(chat_id):
            user_states[chat_id] = "waiting_for_pro_id"
            await event.edit(
                "💎 **Manage PRO Users**\n\n"
                "To Grant or Revoke PRO status, please reply with the user's Telegram ID.\n\n"
                "*(You can get their ID from the 'View Tenants' menu)*",
                buttons=[[Button.inline("🔙 Back to Admin", b"admin_panel")]]
            )
            return
            
        elif data == "admin_view" and is_admin(chat_id):
            tenants = get_tenants()
            msg = "👥 **Current Tenants:**\n\n"
            if not tenants:
                msg += "No tenants added yet."
            else:
                for t in tenants:
                    badge = " 💎 PRO" if (get_user_data(t).get("is_pro", False) or is_admin(t)) else " 🟢 FREE"
                    msg += f"• `{t}`{badge}\n"
            await event.edit(msg, buttons=[[Button.inline("🔙 Back to Admin Panel", b"admin_panel")]])
            
        elif data == "admin_add" and is_admin(chat_id):
            user_states[chat_id] = "waiting_for_add_tenant"
            await event.edit("➕ **Add Tenant**\n\nPlease reply with the Telegram Chat ID of the user you want to grant access to.", buttons=[[Button.inline("🔙 Cancel", b"admin_panel")]])
            
        elif data == "admin_remove" and is_admin(chat_id):
            user_states[chat_id] = "waiting_for_remove_tenant"
            await event.edit("➖ **Remove Tenant**\n\nPlease reply with the Telegram Chat ID of the user you want to revoke access from.", buttons=[[Button.inline("🔙 Cancel", b"admin_panel")]])

        elif data == "ai_attach_promo_image" and is_admin(chat_id):
            state = user_states.get(chat_id)
            if not isinstance(state, dict) or state.get("step") != "waiting_for_ai_approval":
                await event.answer("Session expired.", alert=True)
                return
            state["step"] = "waiting_for_promo_image"
            await event.edit(
                "**Attach Promotional Image**\n\n"
                "Send a photo in this chat right now (or paste a direct `https://` image URL).\n\n"
                "Send `SKIP` to continue without an image, or /cancel to abort.",
                buttons=[[Button.inline("Cancel", b"admin_panel")]]
            )

        elif data == "ai_remove_promo_image" and is_admin(chat_id):
            state = user_states.get(chat_id)
            if not isinstance(state, dict) or state.get("step") != "waiting_for_ai_approval":
                await event.answer("Session expired.", alert=True)
                return
            state.pop("image_path", None)
            state.pop("image_url", None)
            btn_text = state.get("btn_text") or "None"
            btn_url = state.get("btn_url") or ""
            await event.edit(
                f"<b>Bot Promo Preview (Image Removed):</b>\n\n{state.get('message', '')}\n\n<b>Button:</b> [{btn_text}] -> {btn_url}",
                buttons=[
                    [Button.inline("Attach Image (Optional)", b"ai_attach_promo_image")],
                    [Button.inline("Test Preview to Me Only", b"ai_send_preview_self")],
                    [Button.inline("Send to All Tenants", b"ai_send_targets")],
                    [Button.inline("Cancel", b"admin_panel")],
                ],
                parse_mode='html'
            )

        elif data == "ai_send_preview_self" and is_admin(chat_id):
            state = user_states.get(chat_id)
            if not isinstance(state, dict) or state.get("step") != "waiting_for_ai_approval":
                await event.answer("Session expired.", alert=True)
                return
            generated_message = state.get("message", "")
            btn_text = state.get("btn_text")
            btn_url = state.get("btn_url")
            buttons = None
            if btn_text and btn_url:
                from channel_engine import normalize_telegram_url
                norm_url = normalize_telegram_url(btn_url)
                if norm_url:
                    buttons = [[Button.url(btn_text, norm_url)]]
            await send_promo_broadcast_message(
                chat_id,
                generated_message,
                buttons=buttons,
                image_path=state.get("image_path"),
                image_url=state.get("image_url"),
            )
            await event.answer("Test preview sent to your DM!", alert=False)

        elif data in ["ai_approve", "ai_send_targets", "ai_send_custom_3", "ai_send_custom_all"] and is_admin(chat_id):
            state = user_states.get(chat_id)
            if not isinstance(state, dict) or state.get("step") != "waiting_for_ai_approval":
                await event.answer("Session expired.", alert=True)
                return

            generated_message = state.get("message")
            if data == "ai_send_custom_3":
                targets = ["7531221514", "7600806544", "8094046191"]
            elif data == "ai_send_custom_all":
                targets = get_tenants()
            else:
                targets = state.get("targets") or get_tenants()

            btn_text = state.get("btn_text")
            btn_url = state.get("btn_url")
            buttons = None
            if btn_text and btn_url:
                from channel_engine import normalize_telegram_url
                norm_url = normalize_telegram_url(btn_url)
                if norm_url:
                    buttons = [[Button.url(btn_text, norm_url)]]

            image_path = state.get("image_path")
            image_url = state.get("image_url")
            sent_count = 0
            await event.edit(f"Broadcasting message to {len(targets)} recipient(s)...")

            for t_id in targets:
                ok = await send_promo_broadcast_message(
                    int(t_id),
                    generated_message,
                    buttons=buttons,
                    image_path=image_path,
                    image_url=image_url,
                )
                if ok:
                    sent_count += 1
                    await asyncio.sleep(0.3)

            if image_path and os.path.exists(image_path):
                try:
                    os.remove(image_path)
                except Exception:
                    pass
            user_states[chat_id] = None
            await event.edit(
                f"**Broadcast Complete**\n\nDelivered to {sent_count}/{len(targets)} recipient(s).",
                buttons=[[Button.inline("Back to Admin Panel", b"admin_panel")]]
            )

        elif data == "check_official_join":
            import time
            from channel_engine import check_user_channel_membership, DEFAULT_CHANNEL
            loop = asyncio.get_running_loop()
            res = await loop.run_in_executor(None, check_user_channel_membership, chat_id)
            if res.get("joined") is True:
                ud = get_user_data(chat_id, force_refresh=True)
                ud["official_channel_joined"] = True
                ud["official_channel_checked_at"] = int(time.time())
                save_user_data(chat_id, ud)
                try:
                    await event.edit(
                        f"**Thanks for joining {DEFAULT_CHANNEL}.**\n\n"
                        "You're all set — you won't receive any more join reminders.",
                        buttons=get_main_keyboard(chat_id),
                    )
                except Exception:
                    await event.answer(f"Verified! Thanks for joining {DEFAULT_CHANNEL}.", alert=True)
            elif res.get("joined") is False:
                ud = get_user_data(chat_id, force_refresh=True)
                ud["official_channel_joined"] = False
                ud["official_channel_checked_at"] = int(time.time())
                save_user_data(chat_id, ud)
                await event.answer(
                    f"It looks like you haven't joined {DEFAULT_CHANNEL} yet. Tap Join anytime — totally optional!",
                    alert=True,
                )
            else:
                await event.answer("Couldn't verify right now — please try again in a moment.", alert=True)

        else:
            await event.answer("Coming soon!", alert=True)
            
    except MessageNotModifiedError:
        pass

@bot.on(events.NewMessage)
async def text_handler(event):
    if (event.text or "").startswith('/'):
        return
        
    chat_id = event.chat_id
    if not is_tenant(chat_id):
        return
        
    state = user_states.get(chat_id)
    if not state:
        # MANUAL EXTRACTOR
        # (Raw mode: bypasses rules)
        
        # 1. Forwarded message
        if getattr(event.message, 'fwd_from', None):
            mod_text = event.message.text or ""
            await event.reply(f"**Extracted Output:**\n\n{mod_text}" if mod_text else "No text found.")
            return

        # 2. Telegram Link
        if "t.me/" in event.text:
            url = event.text.strip()
            user_data = get_user_data(chat_id)
            user_data["manual_extract_url"] = url
            save_user_data(chat_id, user_data)
            
            import asyncio
            msg = await event.reply("⏳ Fetching post and media using your connected account...")
            
            for _ in range(60):
                await asyncio.sleep(2)
                ud = get_user_data(chat_id)
                res = ud.get("manual_extract_result")
                if res:
                    ud["manual_extract_result"] = ""
                    media_path = ud.get("manual_extract_media")
                    ud["manual_extract_media"] = ""
                    save_user_data(chat_id, ud)
                    
                    try: await msg.delete()
                    except: pass
                    
                    if media_path and os.path.exists(media_path):
                        try:
                            if len(res) > 1024:
                                await event.reply(file=media_path, supports_streaming=True)
                                if len(res) > 4000:
                                    for chunk in [res[i:i+4000] for i in range(0, len(res), 4000)]:
                                        await event.reply(chunk)
                                else:
                                    await event.reply(res)
                            else:
                                await event.reply(res, file=media_path, supports_streaming=True)
                        except Exception as e:
                            await event.reply(f"Fetched text, but failed to upload media: {e}\n\n{res}")
                        finally:
                            if os.path.exists(media_path):
                                try: os.remove(media_path)
                                except: pass
                    else:
                        if len(res) > 4000:
                            for chunk in [res[i:i+4000] for i in range(0, len(res), 4000)]:
                                await event.reply(chunk)
                        else:
                            await event.reply(res)
                    return
            
            await msg.edit("❌ Timeout fetching link. Is your background forwarding engine running?")
            return
            
        return
        
    text = (event.text or '').replace('`', '').strip()
    root_data = get_user_data(chat_id)
    active_pid = _eff_profile_id(chat_id, root_data)
    user_data = get_profile_view(root_data, active_pid)

    # -----------------------------------------------------
    # OTP LOGIN FLOW (Multi-step dict state)
    # -----------------------------------------------------
    if state == "waiting_for_watermark_remove":
        if text.upper() == "CLEAR":
            user_data["ai_watermark_mode"] = "off"
            user_data["ai_watermark_target"] = ""
            user_data["ai_watermark_replace"] = ""
            await event.respond("✅ AI Watermark tools disabled.", buttons=get_main_keyboard(chat_id))
        else:
            user_data["ai_watermark_mode"] = "remove"
            user_data["ai_watermark_target"] = text.strip()
            await event.respond(f"✅ Active! The AI will now hunt for `{text}` and remove it from images.", buttons=get_main_keyboard(chat_id))
        
        _save_prof(chat_id, user_data)
        user_states[chat_id] = None
        
    elif state == "waiting_for_watermark_replace":
        if text.upper() == "CLEAR":
            user_data["ai_watermark_mode"] = "off"
            user_data["ai_watermark_target"] = ""
            user_data["ai_watermark_replace"] = ""
            await event.respond("✅ AI Watermark tools disabled.", buttons=get_main_keyboard(chat_id))
        else:
            if "|" not in text:
                await event.respond("❌ Please use the format: `OldText | NewText`")
                return
                
            parts = text.split("|")
            old_t = parts[0].strip()
            new_t = parts[1].strip()
            
            user_data["ai_watermark_mode"] = "replace"
            user_data["ai_watermark_target"] = old_t
            user_data["ai_watermark_replace"] = new_t
            await event.respond(f"✅ Active! The AI will now hunt for `{old_t}` and replace it with `{new_t}`.", buttons=get_main_keyboard(chat_id))
            
        _save_prof(chat_id, user_data)
        user_states[chat_id] = None
        
    elif isinstance(state, dict):
        step = state.get("step")

        # --- PROFILE CREATE / RENAME (Plain-text names; native bot replies use emojis) ---
        if step == "waiting_for_profile_create_name":
            toggles = get_feature_toggles() or {}
            if not is_profiles_feature_unlocked(chat_id, toggles=toggles):
                user_states[chat_id] = None
                await event.respond("🔒 Multi-Profile is currently locked by the Administrator.", buttons=get_main_keyboard(chat_id))
                return
            updated_root, c_err = create_profile_2(chat_id, raw_name=text)
            user_states[chat_id] = None
            if c_err:
                await event.respond(f"⚠️ {c_err}", buttons=[[Button.inline("🔙 Back to Profiles", b"menu_profiles")]])
                return
            p2_name = get_profile_name(updated_root, "2")
            active_profiles[chat_id] = "2"
            await event.respond(
                f"✅ Profile 2 created as **{p2_name}** and selected.\n\nSet its Sources, Targets, and rules now. Profile 1 was not changed.",
                buttons=get_main_keyboard(chat_id)
            )
            return

        elif step == "waiting_for_profile_rename":
            toggles = get_feature_toggles() or {}
            if not is_profiles_feature_unlocked(chat_id, toggles=toggles):
                user_states[chat_id] = None
                await event.respond("🔒 Multi-Profile is currently locked by the Administrator.", buttons=get_main_keyboard(chat_id))
                return
            target_pid = normalize_profile_id(state.get("profile_id", "1"))
            updated_root, clean_name, r_status = rename_profile(chat_id, target_pid, text)
            if updated_root is None:
                await event.respond(f"⚠️ {r_status or 'Please send a plain-text name (no emojis).'}", buttons=[[Button.inline("❌ Cancel", b"menu_profiles")]])
                return
            user_states[chat_id] = None
            note = " (emojis removed from name)" if r_status == "stripped" else ""
            await event.respond(f"✏️ Profile {target_pid} renamed to **{clean_name}**{note}.", buttons=get_main_keyboard(chat_id))
            return

        # --- SLEEP MODE SETTINGS ---
        elif step == "waiting_for_sleep_settings":
            import re as _sleep_re
            parts = [p.strip() for p in text.split("-")]
            m_full = _sleep_re.match(r"^\s*(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})\s*-\s*(-?\d+(?:\.\d+)?)\s*$", text)
            if not m_full:
                await event.respond("Invalid format. Use `22:00 - 08:00 - 0` or `22:00 - 08:00 - -5`.", buttons=[[Button.inline("Cancel", b"menu_sleep")]])
                return
            s_time, e_time, off_raw = m_full.group(1), m_full.group(2), m_full.group(3)
            cur_sleep = dict(user_data.get("sleep_mode") or {})
            cur_sleep["start_time"] = s_time
            cur_sleep["end_time"] = e_time
            cur_sleep["timezone_offset"] = float(off_raw)
            cur_sleep["enabled"] = True
            update_profile_fields(chat_id, active_pid, {"sleep_mode": cur_sleep})
            user_states[chat_id] = None
            await event.respond(f"Sleep Mode updated and turned ON: `{s_time}` to `{e_time}` (UTC {off_raw}).", buttons=get_main_keyboard(chat_id))
            return
        
        # --- DRIP POSTING ---
        if step == "waiting_for_drip":
            if not text.isdigit():
                await event.respond("❌ Please enter a valid number in seconds (e.g., 30 for 30 seconds, 300 for 5 minutes).")
                return
                
            interval = int(text)
            user_data = _get_prof(chat_id)
            user_data["drip_interval"] = interval
            if interval == 0:
                user_data["drip_queue"] = [] # Clear queue if disabled
            _save_prof(chat_id, user_data)
            
            if interval > 0:
                if interval < 60:
                    readable = f"{interval} seconds"
                elif interval % 60 == 0:
                    readable = f"{interval // 60} minute(s)"
                else:
                    readable = f"{interval // 60}m {interval % 60}s"
                status = f"✅ Drip Posting ENABLED! Messages will be queued and sent every {readable}."
            else:
                status = "❌ Drip Posting DISABLED."
            await event.respond(status, buttons=get_main_keyboard(chat_id))
            user_states[chat_id] = None
            return

        # --- LOGIN STEPS ---
        elif step == "waiting_for_new_pin":
            if not text.isdigit() or len(text) != 4:
                await event.respond("❌ Invalid PIN. Please enter exactly 4 digits (e.g. 1234).")
                return
            user_data = _get_prof(chat_id)
            user_data["deletion_pin"] = text
            _save_prof(chat_id, user_data)
            await event.respond("✅ **Security PIN Set Successfully!**\n\nYou can now execute manual wipes.", buttons=get_main_keyboard(chat_id))
            user_states[chat_id] = None
            return
            
        elif step == "waiting_for_del_limit":
            if not text.isdigit():
                await event.respond("❌ Invalid limit. Please enter a valid number (e.g. 50).")
                return
            limit = int(text)
            user_data = _get_prof(chat_id)
            user_data["auto_delete_limit"] = limit
            _save_prof(chat_id, user_data)
            
            if limit > 0:
                await event.respond(f"✅ **Auto-Delete Limit Set!**\n\nThe bot will now keep exactly {limit} messages in your Target channels. Older messages will be deleted automatically as new ones arrive.", buttons=get_main_keyboard(chat_id))
            else:
                await event.respond("✅ **Auto-Delete Limit Disabled!**", buttons=get_main_keyboard(chat_id))
                
            user_states[chat_id] = None
            return
            
        elif step == "waiting_for_wipe_pin":
            try: await event.message.delete()
            except: pass
            user_data = _get_prof(chat_id)
            pin = user_data.get("deletion_pin")
            if text != pin:
                await event.respond("❌ **INCORRECT PIN!** Wipe canceled.", buttons=get_main_keyboard(chat_id))
                user_states[chat_id] = None
                return
                
            wipe_type = state.get("wipe_type")
            await event.respond(f"✅ **PIN Verified!** Executing wipe: {wipe_type}...\n*(Please wait, this will be handled by the background engine shortly.)*", buttons=get_main_keyboard(chat_id))
            
            # Queue the wipe command for the forwarder engine
            user_data["pending_wipe"] = wipe_type
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            return

        elif step == "waiting_for_manual_session":
            try: await event.message.delete()
            except: pass
            await event.respond("⏳ Testing your session string, please wait...")
            try:
                user_data = get_user_data(chat_id)
                # Use standard Telegram Android API ID for testing the session
                tmp_client = TelegramClient(StringSession(text), 6, "eb06d4abfb49dc3eeb1aeb98ae0f581e")
                await tmp_client.connect()
                if await tmp_client.is_user_authorized():
                    user_data["session_string"] = text
                    user_data["api_id"] = 6
                    user_data["api_hash"] = "eb06d4abfb49dc3eeb1aeb98ae0f581e"
                    save_user_data(chat_id, user_data)
                    user_states[chat_id] = None
                    await tmp_client.disconnect()
                    await event.respond("✅ **Session Successfully Connected!**", buttons=get_main_keyboard(chat_id))
                    
                else:
                    await tmp_client.disconnect()
                    await event.respond("❌ Invalid session string (Not authorized).", buttons=[[Button.inline("🔙 Cancel", b"back")]])
            except Exception as e:
                await event.respond(f"❌ Failed to connect session: {e}", buttons=[[Button.inline("🔙 Cancel", b"back")]])
            return
        
        elif step == "waiting_for_api_id":
            if not text.isdigit():
                await event.respond("❌ `API_ID` must be numbers only. Try again.")
                return
            state["api_id"] = int(text)
            state["step"] = "waiting_for_api_hash"
            await event.respond("Great. Now reply with your `API_HASH` (the long random string).", buttons=[[Button.inline("🔙 Cancel", b"back")]])
            return
            
        elif step == "waiting_for_api_hash":
            state["api_hash"] = text
            state["step"] = "waiting_for_login_method"
            await event.respond(
                "Great! How would you like to connect your account?\n\n"
                "📱 **QR Code (Recommended):** Bypass SMS limits instantly.\n"
                "✉️ **Phone Number:** Standard SMS login.", 
                buttons=[
                    [Button.inline("📱 QR Code Login", b"login_qr")],
                    [Button.inline("✉️ Phone Number", b"login_phone")],
                    [Button.inline("🔙 Cancel", b"back")]
                ]
            )
            return
            
        elif step == "waiting_for_phone":
            try: await event.message.delete()
            except: pass
            state["phone"] = text
            
            # Spin up a temporary client to request the code
            await event.respond("⏳ Requesting Telegram code, please wait...")
            tmp_client = TelegramClient(StringSession(), state["api_id"], state["api_hash"])
            await tmp_client.connect()
            
            try:
                res = await tmp_client.send_code_request(state["phone"])
                login_sessions[chat_id] = {
                    "client": tmp_client,
                    "phone": state["phone"],
                    "phone_code_hash": res.phone_code_hash,
                    "api_id": state["api_id"],
                    "api_hash": state["api_hash"]
                }
                state["step"] = "waiting_for_code"
                
                # Determine where the code went
                delivery_method = str(type(res.type).__name__)
                where = "your Telegram App (Official 'Telegram' Service Account)"
                if "Sms" in delivery_method:
                    where = "an SMS text message"
                elif "Call" in delivery_method:
                    where = "a Phone Call"
                    
                await event.respond(
                    f"📬 **Telegram has sent your login code!**\n\n"
                    f"**Number used:** `{state['phone']}`\n"
                    f"**Delivery Method:** {where} (`{delivery_method}`)\n\n"
                    "⚠️ **CRITICAL INSTRUCTION:** Telegram's security system will instantly block the login if you just send the code normally.\n\n"
                    "👉 **You MUST put spaces between the numbers.**\n"
                    "For example, if your code is `12345`, you must reply with:\n`1 2 3 4 5`\n\n"
                    "*(The bot will automatically remove the spaces for you and delete the message for security)*", 
                    buttons=[
                        [Button.inline("🔁 Resend Code", b"resend_code")],
                        [Button.inline("🔙 Cancel", b"back")]
                    ]
                )
            except Exception as e:
                await event.respond(f"❌ Failed to request code: {e}")
                await tmp_client.disconnect()
                user_states[chat_id] = None
            return
            
        elif step == "waiting_for_code":
            try: await event.message.delete()
            except: pass
            session_data = login_sessions.get(chat_id)
            if not session_data:
                await event.respond("❌ Session expired. Please try connecting again.")
                user_states[chat_id] = None
                return
                
            code = text.replace(" ", "")
            tmp_client = session_data["client"]
            
            try:
                await tmp_client.sign_in(phone=session_data["phone"], code=code, phone_code_hash=session_data["phone_code_hash"])
                
                # Success! Extract the string session
                session_string = tmp_client.session.save()
                await tmp_client.disconnect()
                del login_sessions[chat_id]
                
                # Save to user database
                user_data = get_user_data(chat_id)
                user_data["api_id"] = session_data["api_id"]
                user_data["api_hash"] = session_data["api_hash"]
                user_data["session_string"] = session_string
                save_user_data(chat_id, user_data)
                
                user_states[chat_id] = None
                await event.respond("✅ **Account Successfully Connected!**\n\nYour forwarding engine will boot up momentarily.", buttons=get_main_keyboard(chat_id))
            
            except SessionPasswordNeededError:
                state["step"] = "waiting_for_password"
                await event.respond("🔒 Your account has Two-Step Verification (2FA) enabled.\n\nPlease reply with your password:", buttons=[[Button.inline("🔙 Cancel", b"back")]])
                
            except Exception as e:
                await event.respond(f"❌ Failed to login: {e}")
                await tmp_client.disconnect()
                del login_sessions[chat_id]
                user_states[chat_id] = None
            return
            
        elif step == "waiting_for_password":
            try: await event.message.delete()
            except: pass
            session_data = login_sessions.get(chat_id)
            if not session_data:
                return
            tmp_client = session_data["client"]
            password = text
            try:
                await tmp_client.sign_in(password=password)
                session_string = tmp_client.session.save()
                await tmp_client.disconnect()
                  
                if "msg_id" in session_data:
                    try:
                        await bot.delete_messages(chat_id, session_data["msg_id"])
                    except:
                        pass
                        
                del login_sessions[chat_id]
                
                user_data = get_user_data(chat_id)
                user_data["api_id"] = session_data["api_id"]
                user_data["api_hash"] = session_data["api_hash"]
                user_data["session_string"] = session_string
                save_user_data(chat_id, user_data)
                
                user_states[chat_id] = None
                await event.respond("✅ **Account Successfully Connected!**\n\nYour forwarding engine will boot up momentarily.", buttons=get_main_keyboard(chat_id))
            except Exception as e:
                await event.respond(f"❌ Invalid Password: {e}")
            return

        # --- WORD SWAPPER STEPS ---
        elif step == "waiting_for_old_word":
            state["old_word"] = text
            state["step"] = "waiting_for_new_word"
            await event.respond(f"Okay! Whenever I see `{state['old_word']}`, what should I replace it with?\n\n*(Type the new word, or type `DELETE` to remove this rule)*", buttons=[[Button.inline("🔙 Cancel", b"back")]])
            return
            
        elif step == "waiting_for_new_word":
            old_w = state.get("old_word")
            new_w = text
            
            if "text_swaps" not in user_data:
                user_data["text_swaps"] = {}
                
            if new_w.upper() == "DELETE":
                if old_w in user_data["text_swaps"]:
                    del user_data["text_swaps"][old_w]
                    await event.respond(f"✅ Deleted swap rule for `{old_w}`", buttons=get_main_keyboard(chat_id))
                else:
                    await event.respond(f"❌ Could not find a rule for `{old_w}` to delete.", buttons=get_main_keyboard(chat_id))
            else:
                user_data["text_swaps"][old_w] = new_w
                await event.respond(f"✅ Success! I will now replace `{old_w}` ➡️ `{new_w}`", buttons=get_main_keyboard(chat_id))
            
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            return

    # -----------------------------------------------------
    # STRING BASED STATES (Configs)
    # -----------------------------------------------------
    if state == "waiting_for_sources" or state == "waiting_for_targets":
        if text.upper() == "CLEAR":
            if state == "waiting_for_sources":
                user_data["sources"] = []
            else:
                user_data["targets"] = []
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond("✅ Cleared successfully!", buttons=get_main_keyboard(chat_id))
            return
            
        from telethon.tl.types import PeerChannel, PeerChat, PeerUser
        new_items = []
        if event.fwd_from and event.fwd_from.from_id:
            peer = event.fwd_from.from_id
            if isinstance(peer, PeerChannel):
                new_items.append(f"-100{peer.channel_id}")
            elif isinstance(peer, PeerChat):
                new_items.append(f"-{peer.chat_id}")
            elif isinstance(peer, PeerUser):
                new_items.append(str(peer.user_id))
        elif text:
            new_items = []
            import re
            for x in text.split(','):
                x = x.strip()
                if not x: continue
                if "t.me/c/" in x:
                    match = re.search(r't\.me/c/(\d+)', x)
                    if match:
                        new_items.append(f"-100{match.group(1)}")
                        continue
                elif "t.me/" in x:
                    match = re.search(r't\.me/([^/\?]+)', x)
                    if match:
                        username = match.group(1)
                        if username not in ["c", "joinchat", "+"]:
                            new_items.append(f"@{username}")
                            continue
                new_items.append(x)
        if not new_items:
            await event.respond("❌ I couldn't detect a valid ID. Please forward a message from the channel, or type the ID manually.")
            return
            
        added = []
        removed = []
        
        if state == "waiting_for_sources":
            current_list = list(user_data.get("sources", []) or [])
            conflicts = []
            for item in new_items:
                if item in current_list:
                    current_list.remove(item)
                    removed.append(item)
                else:
                    conflict_pid, conflict_name = find_source_conflict_profile(root_data, item, target_profile_id=active_pid)
                    if conflict_pid:
                        conflicts.append(f"{item} (already in {conflict_name})")
                        continue
                    if len(current_list) >= 15:
                        await event.respond("⚠️ You can only have a maximum of 15 sources. Some items were not added.")
                        break
                    current_list.append(item)
                    added.append(item)
            user_data["sources"] = current_list
            if conflicts:
                await event.respond(
                    "Skipped shared source(s): " + ", ".join(conflicts) + ". A source channel can only belong to one profile."
                )
        else:
            current_list = list(user_data.get("targets", []) or [])
            for item in new_items:
                if item in current_list:
                    current_list.remove(item)
                    removed.append(item)
                else:
                    if len(current_list) >= 15:
                        await event.respond("⚠️ You can only have a maximum of 15 targets. Some items were not added.")
                        break
                    current_list.append(item)
                    added.append(item)
            user_data["targets"] = current_list
            
        _save_prof(chat_id, user_data)
        user_states[chat_id] = None
        
        res_msg = ""
        if added:
            res_msg += f"✅ Added: {', '.join(added)}\n"
        if removed:
            res_msg += f"🗑️ Removed: {', '.join(removed)}\n"
            
        await event.respond(res_msg.strip() or "No changes made.", buttons=get_main_keyboard(chat_id))
        
    elif state == "waiting_for_link":
        upper_text = text.upper()
        if upper_text.startswith("LINK="):
            raw_link_val = text.split("=", 1)[1].strip()
            if raw_link_val.upper() == "CLEAR":
                user_data["replace_all_links_with"] = ""
                _save_prof(chat_id, user_data)
                user_states[chat_id] = None
                await event.respond("✅ Global link cleared! Specific Link Rules still apply if set.", buttons=get_main_keyboard(chat_id))
            else:
                user_data["replace_all_links_with"] = raw_link_val
                _save_prof(chat_id, user_data)
                user_states[chat_id] = None
                await event.respond("✅ Global / positional link(s) updated!", buttons=get_main_keyboard(chat_id))
        elif upper_text.startswith("RULE="):
            rule_body = text.split("=", 1)[1].strip()
            if "->" in rule_body:
                m_kw, rep_url = rule_body.split("->", 1)
            elif "=" in rule_body:
                m_kw, rep_url = rule_body.split("=", 1)
            else:
                m_kw, rep_url = rule_body, ""
            m_kw = m_kw.strip()
            rep_url = rep_url.strip()
            if not m_kw:
                await event.respond("❌ Provide a keyword/domain to match, e.g. `RULE=site1.com -> https://my1.com`")
                return
            rules = list(user_data.get("link_rules", []) or [])
            updated = False
            for r in rules:
                if isinstance(r, dict) and str(r.get("match", "")).strip().lower() == m_kw.lower():
                    r["match"] = m_kw
                    r["replace"] = rep_url
                    updated = True
                    break
            if not updated:
                rules.append({"match": m_kw, "replace": rep_url})
            user_data["link_rules"] = rules
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            target_desc = rep_url if (rep_url and rep_url.upper() != "KEEP") else "KEEP ORIGINAL"
            await event.respond(f"✅ Saved Specific Link Rule: `{m_kw}` ➡️ `{target_desc}`", buttons=get_main_keyboard(chat_id))
        elif upper_text.startswith("DELRULE="):
            m_kw = text.split("=", 1)[1].strip().lower()
            rules = [r for r in (user_data.get("link_rules", []) or []) if not (isinstance(r, dict) and str(r.get("match", "")).strip().lower() == m_kw)]
            user_data["link_rules"] = rules
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond(f"🗑️ Removed link rule matching `{m_kw}`.", buttons=get_main_keyboard(chat_id))
        elif upper_text == "CLEARRULES":
            user_data["link_rules"] = []
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond("🗑️ All Specific Link Rules cleared!", buttons=get_main_keyboard(chat_id))
        elif upper_text.startswith("USER="):
            user_data["replace_all_usernames_with"] = text.split("=", 1)[1].strip()
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond("✅ Global username updated!", buttons=get_main_keyboard(chat_id))
        elif upper_text.startswith("EXCLUDE="):
            user_data["exclude_link_keywords"] = text.split("=", 1)[1].strip()
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond("✅ Link exclusions updated!", buttons=get_main_keyboard(chat_id))
        elif upper_text == "CLEAR EXCLUDE":
            user_data["exclude_link_keywords"] = ""
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond("✅ Link exclusions cleared!", buttons=get_main_keyboard(chat_id))
        else:
            await event.respond("❌ Invalid format. Use `LINK=...`, `RULE=match -> url`, `DELRULE=...`, `USER=...` or `EXCLUDE=...`")
            
    elif state == "waiting_for_image":
        if text.upper() == "CLEAR":
            user_data["image_swap_url"] = ""
            user_data["image_swap_path"] = ""
            await event.respond("✅ Image override cleared!", buttons=get_main_keyboard(chat_id))
        elif event.photo:
            os.makedirs(os.path.join("database", "images"), exist_ok=True)
            img_fname = f"{chat_id}_p2.jpg" if active_pid == "2" else f"{chat_id}.jpg"
            path = os.path.join("database", "images", img_fname)
            await event.download_media(file=path)
            user_data["image_swap_url"] = ""
            user_data["image_swap_path"] = path
            await event.respond("✅ Image override set from your photo!", buttons=get_main_keyboard(chat_id))
        elif text.startswith("http"):
            user_data["image_swap_url"] = text
            user_data["image_swap_path"] = ""
            await event.respond("✅ Image URL override set!", buttons=get_main_keyboard(chat_id))
        else:
            await event.respond("❌ Please send a Photo, a valid URL, or type CLEAR.", buttons=get_main_keyboard(chat_id))
            return
            
        _save_prof(chat_id, user_data)
        user_states[chat_id] = None
    elif state == "waiting_for_signal_images":
        import uuid
        import re as _re
        import time as _time
        from database_manager import (
            MAX_SIGNAL_IMAGES,
            save_signal_image_bytes,
            delete_signal_image_blob,
            append_signal_image_records,
        )
        done_btn = [[Button.inline("✅ Done / Back", b"back_modifications")]]
        is_image_doc = bool(
            getattr(event.message, "document", None)
            and str(getattr(event.message.document, "mime_type", "") or "").lower().startswith("image/")
        )
        if event.photo or is_image_doc:
            raw_bytes = await event.download_media(file=bytes)
            sig_prefix = "p2_" if active_pid == "2" else "sig_"
            img_id = f"{sig_prefix}{uuid.uuid4().hex[:12]}"
            try:
                rec = save_signal_image_bytes(chat_id, img_id, raw_bytes, orig_name=f"mines_{img_id[-6:]}.jpg")
                updated, added, overflow = append_signal_image_records(chat_id, [rec], auto_enable=True, profile_id=active_pid)
                total = len(updated.get("signal_images") or [])
                if added > 0:
                    await event.respond(
                        f"✅ Added photo to Mines Signal Pool (**{total} / {MAX_SIGNAL_IMAGES}**).\n"
                        "Send more photos anytime, or tap **Done / Back** when finished.",
                        buttons=done_btn
                    )
                else:
                    await event.respond(
                        f"⚠️ Pool limit reached (**{MAX_SIGNAL_IMAGES}** images max). Delete old ones or send `CLEAR` to reset.",
                        buttons=done_btn
                    )
            except Exception as img_err:
                await event.respond(f"❌ Could not read that image ({img_err}). Please send a valid photo.", buttons=done_btn)
            return

        txt_clean = text.strip()
        upper_clean = txt_clean.upper()
        if upper_clean in ("DONE", "/DONE"):
            user_states[chat_id] = None
            await event.respond("✅ Mines Signal Pool saved!", buttons=get_main_keyboard(chat_id))
            return
        if upper_clean == "CLEAR":
            for item in (user_data.get("signal_images") or []):
                delete_signal_image_blob(chat_id, item)
            user_data["signal_images"] = []
            user_data["signal_image_enabled"] = False
            _save_prof(chat_id, user_data)
            await event.respond("🗑 All Mines signal images cleared and replacer paused.", buttons=done_btn)
            return
        if upper_clean in ("ON", "ENABLE"):
            user_data["signal_image_enabled"] = True
            _save_prof(chat_id, user_data)
            await event.respond(f"🟢 Mines Signal Multi-Image Pool turned **ON** ({len(user_data.get('signal_images') or [])} images).", buttons=done_btn)
            return
        if upper_clean in ("OFF", "DISABLE"):
            user_data["signal_image_enabled"] = False
            _save_prof(chat_id, user_data)
            await event.respond("🔴 Mines Signal Multi-Image Pool turned **OFF**.", buttons=done_btn)
            return
        if upper_clean.startswith("MODE="):
            mode_val = txt_clean.split("=", 1)[1].strip().lower()
            user_data["signal_image_mode"] = "sequence" if mode_val in ("sequence", "seq", "order", "ordered") else "random"
            _save_prof(chat_id, user_data)
            await event.respond(f"✅ Pick mode set to `{user_data['signal_image_mode']}`.", buttons=done_btn)
            return
        if upper_clean.startswith("KEYWORDS="):
            user_data["signal_image_keywords"] = txt_clean.split("=", 1)[1].strip()[:400]
            _save_prof(chat_id, user_data)
            await event.respond(f"✅ Extra keywords updated: `{user_data['signal_image_keywords'] or '(none)'}`", buttons=done_btn)
            return
        if upper_clean == "CLEAR KEYWORDS":
            user_data["signal_image_keywords"] = ""
            _save_prof(chat_id, user_data)
            await event.respond("✅ Extra keywords cleared (built-in Mines signal detection remains active).", buttons=done_btn)
            return

        url_matches = [u.strip() for u in _re.split(r'[\r\n\s]+', txt_clean) if u.strip().lower().startswith(("http://", "https://"))]
        if url_matches:
            sig_prefix = "p2_" if active_pid == "2" else "sig_"
            recs = [
                {
                    "id": f"{sig_prefix}{uuid.uuid4().hex[:12]}",
                    "name": u.split("?")[0].rstrip("/").split("/")[-1][:120] or "image_url",
                    "path": "",
                    "url": u,
                    "media_key": "",
                    "ext": "jpg",
                    "size": 0,
                    "created_at": int(_time.time()),
                }
                for u in url_matches
            ]
            updated, added, overflow = append_signal_image_records(chat_id, recs, auto_enable=True, profile_id=active_pid)
            total = len(updated.get("signal_images") or [])
            extra = f" ({overflow} skipped due to 30-image limit)" if overflow else ""
            await event.respond(f"✅ Added **{added}** image link(s) to Mines Signal Pool (**{total} / {MAX_SIGNAL_IMAGES}**){extra}.", buttons=done_btn)
            return

        await event.respond(
            "❌ Send **1 or more photos** directly, paste **image URLs**, or reply with `ON`, `OFF`, `MODE=random`, `MODE=sequence`, `KEYWORDS=...`, `CLEAR`, or `DONE`.",
            buttons=done_btn
        )
        return
    elif state == "waiting_for_payment_replace":
        user_data = _get_prof(chat_id)
        txt_clean = text.strip()
        upper_clean = txt_clean.upper()
        back_btns = [[Button.inline("⚙️ Back to Settings", b"menu_settings")], [Button.inline("🏠 Main Menu", b"back")]]
        if upper_clean == "CLEAR":
            user_data["payment_replacement_text"] = ""
            user_data["payment_details_mode"] = "strip"
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond("🗑 Replacement account details cleared (Smart Strip remains active if ON).", buttons=back_btns)
            return
        if upper_clean == "OFF":
            user_data["strip_payment_details"] = False
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond("🔴 Account Details Strip & Replace turned **OFF**.", buttons=back_btns)
            return
        if upper_clean == "STRIP":
            user_data["strip_payment_details"] = True
            user_data["payment_details_mode"] = "strip"
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond("🧹 Switched to **Smart Strip** mode (competitor accounts will be removed).", buttons=back_btns)
            return
        if txt_clean:
            user_data["payment_replacement_text"] = txt_clean[:1200]
            user_data["payment_details_mode"] = "replace"
            user_data["strip_payment_details"] = True
            _save_prof(chat_id, user_data)
            user_states[chat_id] = None
            await event.respond(
                f"✅ **Account Replacement Saved & Activated!**\n\nAny detected bank account or crypto wallet block will now be replaced cleanly with:\n`{txt_clean[:600]}`",
                buttons=back_btns
            )
            return
        await event.respond("❌ Reply with your replacement bank/crypto details, or `STRIP`, `OFF`, `CLEAR`.")
        return
    elif state == "waiting_for_video":
        user_data = _get_prof(chat_id)
        if text.upper() == "CLEAR":
            user_data["video_swap_url"] = ""
            user_data["video_swap_path"] = ""
            await event.respond(" \U0001f5bc\ufe0f Video override cleared!", buttons=get_main_keyboard(chat_id))
        elif getattr(event.message, 'video', None) or getattr(event.message, 'document', None):
            m = await event.respond(" \u23f3 Downloading video, please wait...")
            vid_fname = f"{chat_id}_p2_vid_override" if active_pid == "2" else f"{chat_id}_vid_override"
            path = await event.message.download_media(file=f"database/images/{vid_fname}")
            user_data["video_swap_path"] = path
            user_data["video_swap_url"] = ""
            await m.edit(" \U0001f3a5 Video override set from your file!", buttons=get_main_keyboard(chat_id))
        elif text.startswith("http"):
            user_data["video_swap_url"] = text
            user_data["video_swap_path"] = ""
            await event.respond(" \U0001f3a5 Video URL override set!", buttons=get_main_keyboard(chat_id))
        else:
            await event.respond(" \u26a0\ufe0f Please send a Video file, a valid URL, or type CLEAR.", buttons=get_main_keyboard(chat_id))
            return
            
        _save_prof(chat_id, user_data)
        user_states[chat_id] = None
        
    # -----------------------------------------------------
    # ADMIN SYSTEM
    # -----------------------------------------------------
    elif state == "waiting_for_cta_add":
        if "|" not in text:
            await event.respond("❌ Invalid format. Please use `Button Text | URL`", buttons=[[Button.inline("🔙 Back", b"menu_cta")]])
            return
            
        parts = text.split("|", 1)
        btn_text = parts[0].strip()
        btn_url = parts[1].strip()
        
        if not btn_url.startswith("http"):
            btn_url = "https://" + btn_url
            
        user_data = _get_prof(chat_id)
        if "cta_buttons" not in user_data:
            user_data["cta_buttons"] = []
            
        user_data["cta_buttons"].append({"text": btn_text, "url": btn_url})
        _save_prof(chat_id, user_data)
        
        user_states[chat_id] = None
        await event.respond(f"✅ Added Button:\n`{btn_text}` -> {btn_url}", buttons=get_main_keyboard(chat_id))
        return

    elif state == "waiting_for_feedback":
        if text.startswith("/"):
            user_states[chat_id] = None
            await event.respond("Cancelled.", buttons=get_main_keyboard(chat_id))
            return
            
        admin_id = os.getenv("ADMIN_ID")
        if admin_id:
            try:
                await bot.send_message(
                    int(admin_id),
                    f"💡 **New Feature Request!**\n\n👤 From: `{chat_id}`\n\n💬 Message:\n_{text}_"
                )
            except Exception as e:
                print(f"Failed to forward feedback to admin: {e}")
                
        # Mark as given feedback so mini app doesn't pop up again
        ud = get_user_data(chat_id)
        submitted = ud.get("feedback_submitted_count", 0)
        ud["feedback_submitted_count"] = submitted + 1
        save_user_data(chat_id, ud)
        
        user_states[chat_id] = None
        await event.respond("✅ **Thank you!** Your idea has been sent directly to the developer.", buttons=get_main_keyboard(chat_id))
        return

    elif state == "waiting_for_pro_id" and is_admin(chat_id):
        target_uid = text.strip()
        if not target_uid.lstrip("-").isdigit():
            await event.respond("❌ Invalid ID. It must be a number.", buttons=get_main_keyboard(chat_id))
            user_states[chat_id] = None
            return
            
        target_uid = int(target_uid)
        t_data = get_user_data(target_uid)
        
        user_states[chat_id] = {"step": "waiting_for_pro_duration", "target_uid": target_uid}
        
        buttons = [
            [Button.inline("1 Month", b"pro_1_month"), Button.inline("3 Months", b"pro_3_months")],
            [Button.inline("6 Months", b"pro_6_months"), Button.inline("Lifetime", b"pro_lifetime")],
            [Button.inline("❌ Revoke PRO", b"pro_revoke")],
            [Button.inline("🔙 Cancel", b"admin_panel")]
        ]
        
        status_text = "🟢 Active" if t_data.get("is_pro") else "🔴 Inactive"
        expiry = t_data.get("pro_expiry", "N/A") if t_data.get("is_pro") else "-"
        if t_data.get("is_pro") and not t_data.get("pro_expiry"): expiry = "Lifetime"
        
        await event.respond(
            f"**Manage PRO Subscription**\n\n"
            f"👤 User: `{target_uid}`\n"
            f"📊 Status: {status_text}\n"
            f"⏳ Expires: {expiry}\n\n"
            f"Select a subscription duration to apply:",
            buttons=buttons
        )
        return

    elif state == "waiting_for_broadcast":
        if is_admin(chat_id):
            tenants = get_tenants()
            sent_count = 0
            
            # Send status message first
            status_msg = await event.respond(f"⏳ Broadcasting to {len(tenants)} tenants...")
            
            for tenant_id in tenants:
                try:
                    # By passing event.message, Telethon perfectly copies text, photos, documents, and formatting!
                    await bot.send_message(int(tenant_id), event.message)
                    sent_count += 1
                    # Slight delay to prevent Telegram rate-limiting if there are many tenants
                    await asyncio.sleep(0.5) 
                except Exception:
                    pass
                    
            user_states[chat_id] = None
            await status_msg.edit(f"✅ **Broadcast Complete!**\n\nMessage successfully delivered to {sent_count}/{len(tenants)} tenants.", buttons=get_main_keyboard(chat_id))
            
    elif state == "waiting_for_add_tenant":
        if is_admin(chat_id):
            tenants = get_tenants()
            if text not in tenants:
                tenants.append(text)
                save_tenants(tenants)
                await event.respond(f"✅ Added tenant ID: `{text}`", buttons=get_main_keyboard(chat_id))
                try:
                    await bot.send_message(int(text), "🎉 **Account Activated!**\n\nThe Administrator has just granted you access.\nPlease send /start to open your dashboard!")
                except Exception:
                    pass
            else:
                await event.respond(f"⚠️ Tenant ID `{text}` is already added.", buttons=get_main_keyboard(chat_id))
            user_states[chat_id] = None
            
    elif state == "waiting_for_ai_prompt":
        if is_admin(chat_id):
            status_msg = await event.respond("Generating announcement with Google Gemini...")
            try:
                from channel_engine import generate_broadcast_message
                res = generate_broadcast_message(intent="custom", user_prompt=text, strip_emojis=True)
                clean_text = res["generated_message"]

                user_states[chat_id] = {
                    "step": "waiting_for_ai_approval",
                    "message": clean_text
                }

                await status_msg.edit(
                    f"**Generated Broadcast Preview:**\n\n{clean_text}\n\n**Select recipients to deliver:**",
                    buttons=[
                        [Button.inline("Test Preview to Me Only", b"ai_send_preview_self")],
                        [Button.inline("Send to 3 Disconnected Tenants", b"ai_send_custom_3")],
                        [Button.inline("Send to All Tenants", b"ai_send_custom_all")],
                        [Button.inline("Cancel", b"admin_panel")]
                    ],
                    parse_mode='html'
                )
            except Exception as e:
                await status_msg.edit(f"Failed to generate: {e}", buttons=[[Button.inline("Back", b"admin_panel")]])

    elif isinstance(state, dict) and state.get("step") == "waiting_for_promo_bot_handle":
        if is_admin(chat_id):
            from channel_engine import extract_bot_handle_and_url
            handle, url = extract_bot_handle_and_url(text)
            if not handle or not url:
                await event.respond("Please send a valid bot `@username` or `https://t.me/...` link (or /cancel).")
                return
            user_states[chat_id] = {
                "step": "waiting_for_promo_bot_pitch",
                "bot_handle": handle,
                "bot_url": url
            }
            await event.respond(
                f"Target set to **{handle}** ({url}).\n\n"
                "Now send a short name and 1-2 line pitch for what this bot does.\n"
                "Format example: `WP Studio - generate scripts, scenes, and web projects fast from Telegram.`",
                buttons=[[Button.inline("Cancel", b"admin_panel")]]
            )

    elif isinstance(state, dict) and state.get("step") == "waiting_for_promo_bot_pitch":
        if is_admin(chat_id):
            bot_handle = state.get("bot_handle", "")
            bot_url = state.get("bot_url", "")
            bot_name = ""
            pitch = text.strip()
            if " - " in pitch:
                parts = pitch.split(" - ", 1)
                bot_name = parts[0].strip()
                pitch = parts[1].strip()
            status_msg = await event.respond("Writing bot promotion message with Gemini...")
            try:
                from channel_engine import generate_broadcast_message
                res = generate_broadcast_message(
                    intent="promote_bot",
                    user_prompt=pitch,
                    bot_name=bot_name,
                    bot_handle=bot_url or bot_handle,
                    strip_emojis=True
                )
                clean_text = res["generated_message"]
                btn_text = res.get("suggested_button_text") or f"Try {bot_name or bot_handle}"
                btn_url = res.get("suggested_button_url") or bot_url

                user_states[chat_id] = {
                    "step": "waiting_for_ai_approval",
                    "message": clean_text,
                    "btn_text": btn_text,
                    "btn_url": btn_url,
                    "targets": get_tenants()
                }
                await status_msg.edit(
                    f"<b>Bot Promo Preview:</b>\n\n{clean_text}\n\n<b>Bot Button:</b> [{btn_text}] (opens {btn_url})",
                    buttons=[
                        [Button.inline("Attach Image (Optional)", b"ai_attach_promo_image")],
                        [Button.inline("Test Preview to Me Only", b"ai_send_preview_self")],
                        [Button.inline("Send to All Tenants", b"ai_send_targets")],
                        [Button.inline("Cancel", b"admin_panel")]
                    ],
                    parse_mode='html'
                )
            except Exception as e:
                await status_msg.edit(f"Failed to generate bot promo: {e}", buttons=[[Button.inline("Back", b"admin_panel")]])

    elif isinstance(state, dict) and state.get("step") == "waiting_for_promo_image":
        if is_admin(chat_id):
            upper_txt = (text or "").strip().upper()
            media_src = None
            if upper_txt == "SKIP":
                state["step"] = "waiting_for_ai_approval"
            elif getattr(event, "photo", None):
                os.makedirs(os.path.join("database", "images"), exist_ok=True)
                path = os.path.join("database", "images", f"promo_{chat_id}.jpg")
                await event.download_media(file=path)
                state["image_path"] = path
                state.pop("image_url", None)
                state["step"] = "waiting_for_ai_approval"
                media_src = path
            elif (text or "").strip().startswith(("http://", "https://")):
                state["image_url"] = text.strip()
                state.pop("image_path", None)
                state["step"] = "waiting_for_ai_approval"
                media_src = state["image_url"]
            else:
                await event.respond("Please send a photo or a valid https image URL (or send SKIP).")
                return

            btn_text = state.get("btn_text") or "Open Bot"
            btn_url = state.get("btn_url") or ""
            img_label = "Attached" if (state.get("image_path") or state.get("image_url")) else "None"
            preview_btns = [
                [Button.inline("Change Image" if img_label == "Attached" else "Attach Image (Optional)", b"ai_attach_promo_image")],
            ]
            if img_label == "Attached":
                preview_btns.append([Button.inline("Remove Image", b"ai_remove_promo_image")])
            preview_btns.extend([
                [Button.inline("Test Preview to Me Only", b"ai_send_preview_self")],
                [Button.inline("Send to All Tenants", b"ai_send_targets")],
                [Button.inline("Cancel", b"admin_panel")],
            ])
            await event.respond(
                f"<b>Bot Promo Ready (Image: {img_label}):</b>\n\n{state.get('message', '')}\n\n<b>Bot Button:</b> [{btn_text}] (opens {btn_url})",
                file=media_src,
                buttons=preview_btns,
                parse_mode='html'
            )
            
    elif state == "waiting_for_remove_tenant":
        if is_admin(chat_id):
            tenants = get_tenants()
            if text in tenants:
                tenants.remove(text)
                save_tenants(tenants)
                await event.respond(f"✅ Removed tenant ID: `{text}`", buttons=get_main_keyboard(chat_id))
            else:
                await event.respond(f"❌ Tenant ID `{text}` not found.", buttons=get_main_keyboard(chat_id))
            user_states[chat_id] = None


@bot.on(events.InlineQuery)
async def inline_handler(event):
    chat_id = event.sender_id
    if not is_tenant(chat_id):
        await event.answer([])
        return
        
    query = event.text.lower().strip()
    builder = event.builder
    
    results = []
    
    if query == "pause":
        results.append(
            builder.article(
                title="Pause Forwarding Engine",
                description="Click to instantly pause your engine.",
                text="❌ I have manually **PAUSED** my forwarding engine.",
                buttons=[Button.inline("Confirm Pause", b"inline_pause")]
            )
        )
    elif query == "resume":
        results.append(
            builder.article(
                title="Resume Forwarding Engine",
                description="Click to instantly resume your engine.",
                text="✅ I have manually **RESUMED** my forwarding engine.",
                buttons=[Button.inline("Confirm Resume", b"inline_resume")]
            )
        )
    else:
        results.append(
            builder.article(
                title="Quick Commands",
                description="Type '@yourbot pause' or '@yourbot resume'",
                text="You can use `@yourbot pause` or `@yourbot resume` to quickly control your engine from any chat!"
            )
        )
        
    await event.answer(results)

@bot.on(events.CallbackQuery(data=b"inline_pause"))
async def handle_inline_pause(event):
    chat_id = event.sender_id
    if not is_tenant(chat_id): return
    ud = get_user_data(chat_id)
    ud["is_active"] = False
    save_user_data(chat_id, ud)
    await event.edit("❌ **Forwarding Engine Paused.**")

@bot.on(events.CallbackQuery(data=b"inline_resume"))
async def handle_inline_resume(event):
    chat_id = event.sender_id
    if not is_tenant(chat_id): return
    ud = get_user_data(chat_id)
    ud["is_active"] = True
    save_user_data(chat_id, ud)
    await event.edit("✅ **Forwarding Engine Resumed.**")


@bot.on(events.NewMessage(pattern='/admin_logs'))
async def admin_logs_handler(event):
    chat_id = event.chat_id
    if not is_admin(chat_id):
        return
        
    try:
        with open('forwarder.log', 'r', encoding='utf-8') as log_file:
            logs = log_file.readlines()[-30:]
            log_text = "".join(logs)
            if not log_text:
                await event.respond("Logs are empty.")
            else:
                await event.respond(f"**Latest Logs:**\n{log_text[-3500:]}")
    except Exception as e:
        await event.respond(f"Failed to read logs: {e}")

@bot.on(events.NewMessage(pattern=r'^/(ai_)?broadcast'))
async def ai_broadcast_cmd_handler(event):
    chat_id = event.chat_id
    if not is_admin(chat_id):
        return
    await event.respond(
        "**AI Broadcast Assistant**\n\n"
        "Choose a broadcast action below:\n\n"
        "• **1-Click Reconnect Alert** -> Writes a clear reconnect notice and targets the 3 disconnected tenants.\n"
        "• **Promote Another Bot** -> Introduces another bot (e.g. WP Studio) with a direct clickable button.\n"
        "• **Custom AI Prompt** -> Prompt Gemini with your custom instructions.\n",
        buttons=[
            [Button.inline("1-Click Reconnect Alert (3 Tenants)", b"ai_quick_reconnect_3")],
            [Button.inline("Promote Another Bot (AI)", b"ai_promote_bot_mode")],
            [Button.inline("Custom AI Prompt", b"ai_prompt_mode")],
            [Button.inline("Back to Admin Panel", b"admin_panel")]
        ]
    )

async def memory_cleanup_loop():
    import gc
    while True:
        await asyncio.sleep(60)
        gc.collect()
        try:
            import ctypes
            libc = ctypes.CDLL("libc.so.6")
            libc.malloc_trim(0)
        except Exception:
            pass

async def bot_heartbeat_loop():
    import json
    import time
    while True:
        try:
            with open('bot_status.json', 'w') as f:
                json.dump({"last_seen": time.time(), "status": "online"}, f)
        except Exception:
            pass
        await asyncio.sleep(15)

async def main():
    import json
    import time
    from telethon.errors.rpcerrorlist import AccessTokenExpiredError

    print("Starting WP Relay Control Bot...")
    token = (os.getenv('BOT_TOKEN') or '').strip()
    if not token:
        print("[CONTROL BOT] No BOT_TOKEN configured. Standing by...")
        while True:
            try:
                with open('bot_status.json', 'w') as f:
                    json.dump({"last_seen": time.time(), "status": "idle_no_token"}, f)
            except Exception:
                pass
            await asyncio.sleep(30)

    try:
        await bot.start(bot_token=token)
        print("WP Relay Control Bot connected successfully.")
    except (AccessTokenExpiredError, Exception) as e:
        print(f"[CONTROL BOT WARNING] Bot authentication failed ({e}). Standing by.")
        while True:
            try:
                with open('bot_status.json', 'w') as f:
                    json.dump({"last_seen": time.time(), "status": "offline_auth_error", "error": str(e)}, f)
            except Exception:
                pass
            await asyncio.sleep(30)
        return

    bot.loop.create_task(memory_cleanup_loop())
    bot.loop.create_task(bot_heartbeat_loop())
    await bot.run_until_disconnected()

if __name__ == '__main__':
    bot.loop.run_until_complete(main())

