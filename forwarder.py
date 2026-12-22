import os
import sys
import time
import datetime
import json
import re
import random
import asyncio

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

media_cache_memory = {}

def trim_memory():
    import gc
    gc.collect()
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6")
        libc.malloc_trim(0)
    except Exception:
        pass

class Logger(object):
    def __init__(self):
        self.terminal = sys.stdout
        self.log = open("forwarder.log", "a", encoding="utf-8")

    def write(self, message):
        try:
            self.terminal.write(message)
        except Exception:
            try:
                enc = getattr(self.terminal, 'encoding', None) or 'utf-8'
                safe_msg = message.encode(enc, errors='replace').decode(enc)
                self.terminal.write(safe_msg)
            except Exception:
                pass
        try:
            self.log.write(message)
            self.log.flush()
        except Exception:
            pass

    def flush(self):
        try:
            self.terminal.flush()
        except Exception:
            pass
        try:
            self.log.flush()
        except Exception:
            pass

sys.stdout = Logger()
sys.stderr = sys.stdout
import re
from telethon import TelegramClient, events
from telethon.tl.types import MessageMediaWebPage
from telethon.sessions import StringSession
from telethon.errors import (
    AuthKeyUnregisteredError, AuthKeyInvalidError,
    SessionRevokedError, SessionExpiredError, UserDeactivatedBanError
)

from database_manager import (
    get_all_users, get_user_data, save_user_data, save_message_map, get_feature_toggles,
    get_active_profile_ids, get_profile_view, get_profile_name, update_profile_fields,
    normalize_profile_id,
)

active_clients = {}
tenant_cooldowns = {}
processed_messages_cache = {}

def get_canonical_id(peer):
    if peer is None:
        return ""
    try:
        from telethon import utils
        pid = utils.get_peer_id(peer)
        s = str(pid).strip()
        if s.startswith("-100"):
            return s[4:]
        return s.lstrip("-")
    except Exception:
        pass
    s = str(getattr(peer, 'id', peer)).strip()
    if s.startswith("-100"):
        return s[4:]
    if s.startswith("100") and len(s) > 10:
        return s[3:]
    return s.lstrip("-").lower().lstrip("@")

def is_duplicate_message(chat_id, source_chat_id, msg_id):
    now = time.time()
    if len(processed_messages_cache) > 3000:
        to_del = [k for k, ts in list(processed_messages_cache.items()) if now - ts > 300]
        for k in to_del:
            processed_messages_cache.pop(k, None)

    src_canon = get_canonical_id(source_chat_id)
    key = (str(chat_id), src_canon, str(msg_id))
    if key in processed_messages_cache:
        if now - processed_messages_cache[key] < 180:
            return True
    processed_messages_cache[key] = now
    return False

db_semaphore = asyncio.Semaphore(10)
restricted_download_semaphore = asyncio.Semaphore(1)  # Prevent mass OOM from concurrent restricted downloads
forward_semaphore = asyncio.Semaphore(15)  # Limit concurrent message processing to prevent OOM on massive channel dumps

import datetime
import time

def is_pro(chat_id):
    import os
    if str(chat_id) == str(os.getenv("ADMIN_ID", "")).strip(): return True
    return get_user_data(chat_id).get("is_pro", False)

def is_in_sleep_mode(user_data):
    sleep_mode = user_data.get("sleep_mode", {})
    if not sleep_mode.get("enabled"): return False
    
    offset = float(sleep_mode.get("timezone_offset", 0))
    now = datetime.datetime.utcnow() + datetime.timedelta(hours=offset)
    current_time = now.strftime("%H:%M")
    
    start = sleep_mode.get("start_time", "22:00")
    end = sleep_mode.get("end_time", "08:00")
    
    if start < end:
        return start <= current_time <= end
    else:
        return current_time >= start or current_time <= end

def _split_url_trailing(url_str):
    """Separate trailing sentence/Markdown closing chars like ), ., ! from a matched URL."""
    trail = ""
    core = url_str
    while core:
        ch = core[-1]
        if ch in ".,;!?'\"]":
            trail = ch + trail
            core = core[:-1]
        elif ch == ")" and core.count(")") > core.count("("):
            trail = ch + trail
            core = core[:-1]
        else:
            break
    return core, trail


def _format_link_replacement(original_core, replacement_url):
    """Apply http-prefix parity unless explicit scheme parity is already matched."""
    rep = replacement_url.strip()
    if not original_core.lower().startswith("http"):
        return re.sub(r"^https?://", "", rep, flags=re.IGNORECASE)
    return rep


def _parse_multi_link_targets(raw_global):
    """Split multi-link Global Link input (newline or '|' separated) into ordered targets."""
    if not raw_global:
        return []
    return [part.strip() for part in re.split(r"[\r\n|]+", str(raw_global)) if part.strip()]


def apply_rules(text, user_data):
    if not text:
        return text

    protected_tokens = []

    def _shield(value):
        token = f"\x00WPPROTECT_{len(protected_tokens)}\x00"
        protected_tokens.append(value)
        return token

    # 1. Text Swaps (shield substituted URLs/@handles so Global Link doesn't overwrite them)
    swaps = user_data.get("text_swaps", {}) or {}
    for old_w, new_w in swaps.items():
        if old_w and new_w:
            if re.search(r"(?i)(?:https?://|www\.|t\.me/|telegram\.me/|@|\.[a-z]{2,6}\b)", str(new_w)):
                text = re.sub(re.escape(old_w), lambda _m, rep=new_w: _shield(rep), text, flags=re.IGNORECASE)
            else:
                text = re.sub(re.escape(old_w), new_w, text, flags=re.IGNORECASE)

    # 1.5 Specific Per-Link Rules (match URL domain/keyword -> specific URL or KEEP original)
    raw_rules = user_data.get("link_rules", []) or []
    link_rules = []
    if isinstance(raw_rules, list):
        for r in raw_rules:
            if isinstance(r, dict):
                m_kw = str(r.get("match", "") or "").strip()
                rep_url = str(r.get("replace", "") or "").strip()
                if m_kw:
                    link_rules.append((m_kw.lower(), rep_url))

    if link_rules:
        any_url_pattern = (
            r'(?i)(?:https?://|www\.)[^\s]+'
            r'|\b(?:t\.me|telegram\.me)/[^\s]+'
            r'|\b[a-zA-Z0-9.-]+\.(?:com|net|org|io|co|me|gl|ly|tv|ai|app|dev|link|click|site|xyz|bet|casino|game|vip|pro|top|club|online)\b(?:/[^\s]*)?'
            r'|\b(?:youtube\.com|youtu\.be|instagram\.com|twitter\.com|x\.com|facebook\.com|tiktok\.com|bit\.ly)\b[^\s]*'
        )

        def specific_link_replacer(match):
            raw_match = match.group(0)
            core, trail = _split_url_trailing(raw_match)
            core_lower = core.lower()
            for m_kw, rep_url in link_rules:
                if m_kw in core_lower:
                    if not rep_url or rep_url.upper() == "KEEP":
                        return _shield(raw_match)
                    return _shield(_format_link_replacement(core, rep_url) + trail)
            return raw_match

        text = re.sub(any_url_pattern, specific_link_replacer, text)

    # 2. Replace Links (Single Global Link OR Positional Multi-Link Slots via newline / '|')
    fallback_links = _parse_multi_link_targets(user_data.get("replace_all_links_with", ""))
    if fallback_links:
        # Match http/https, www, domain.com/path, and common domains without protocol (excluding t.me)
        url_pattern = r'(?i)(?:https?://|www\.)(?!(?:t\.me|telegram\.me))[^\s]+|\b(?!(?:t\.me|telegram\.me))[a-zA-Z0-9.-]+\.(?:com|net|org|io|co|me|gl|ly|tv|ai|app|dev|link|click|site|xyz|bet|casino|game|vip|pro|top|club|online)\b(?:/[^\s]*)?|\b(?:youtube\.com|youtu\.be|instagram\.com|twitter\.com|x\.com|facebook\.com|tiktok\.com|bit\.ly)\b[^\s]*'
        exclude_keywords = [k.strip().lower() for k in user_data.get("exclude_link_keywords", "").split(",") if k.strip()]
        slot_index = [0]

        def link_replacer(match):
            matched_str = match.group(0)
            core, trail = _split_url_trailing(matched_str)
            core_lower = core.lower()

            for ex in exclude_keywords:
                if ex in core_lower:
                    return matched_str

            idx = min(slot_index[0], len(fallback_links) - 1)
            slot_index[0] += 1
            chosen = fallback_links[idx]

            if chosen.upper() == "KEEP":
                return matched_str

            return _shield(_format_link_replacement(core, chosen) + trail)

        text = re.sub(url_pattern, link_replacer, text)

    # 3. Replace Usernames AND Telegram DM/Group Links
    user_replacement = user_data.get("replace_all_usernames_with", "").strip()
    if user_replacement:
        username_pattern = r'(?i)(?:https?://)?(?:t\.me/|telegram\.me/|@)[\w_+]+'

        def username_replacer(match):
            matched = match.group(0)
            if 't.me' in matched.lower() or 'telegram.me' in matched.lower():
                if user_replacement.startswith('@'):
                    return f't.me/{user_replacement[1:]}'
                return user_replacement
            return user_replacement

        text = re.sub(username_pattern, username_replacer, text)

    # Restore shielded custom replacements & kept links
    for idx, original_val in enumerate(protected_tokens):
        text = text.replace(f"\x00WPPROTECT_{idx}\x00", original_val)
    # 4. Smart Strip / Replace Account & Payment Details (Crypto & Banks)
    if user_data.get("strip_payment_details", False):
        text = process_payment_details(text, user_data)

    return text


_ETH_ADDR_RE = re.compile(r'\b0x[a-fA-F0-9]{40}\b')
_BTC_ADDR_RE = re.compile(r'(?<![a-zA-Z0-9])(?:bc1[a-z0-9]{39,59}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})(?![a-zA-Z0-9])')
_TRON_ADDR_RE = re.compile(r'(?<![a-zA-Z0-9])T[a-km-zA-HJ-NP-Z1-9]{33}(?![a-zA-Z0-9])')
_TON_ADDR_RE = re.compile(r'(?<![a-zA-Z0-9_-])(?:EQ|UQ)[A-Za-z0-9_-]{46}(?![a-zA-Z0-9_-])')
_LTC_ADDR_RE = re.compile(r'(?<![a-zA-Z0-9])ltc1[a-z0-9]{39,59}(?![a-z0-9])')
_IBAN_RE = re.compile(r'\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b')
_CRYPTO_LABEL_RE = re.compile(r'\b(?:wallet|address|trc[\s-]?20|erc[\s-]?20|bep[\s-]?20|usdt|usdc|btc|bitcoin|eth|ethereum|bnb|sol|solana|ton|ltc|trx|tron|binance\s*pay|bybit(?:\s*(?:id|uid|pay))?|crypto)\b', re.I)
_BASE58_CANDIDATE_RE = re.compile(r'(?<![a-zA-Z0-9])[1-9A-HJ-NP-Za-km-z]{32,44}(?![a-zA-Z0-9])')
_ACCT_NON_PAYMENT_PHRASE_RE = re.compile(r'\b(?:create|register|open|make|set\s*up|setup|verify|new|free|demo|vip|sign\s*up)\s+(?:an?\s+)?account\b', re.I)
_PAYMENT_FIELD_LABEL_RE = re.compile(
    r'(?:'
    r'\b(?:account|acct|acc|a/c)\s*(?:details?|name|holder|no\.?|num(?:ber)?|info|id)\b'
    r'|(?:^|[\s\W])(?:account|acct|acc|a/c)\s*[:=\-–👉➡]'
    r'|\b(?:bank\s*(?:name|details?|account|acct|no\.?|num(?:ber)?|transfer)|receiving\s*bank|beneficiary(?:\s*(?:name|bank|account))?)\b'
    r'|(?:^|[\s\W])bank\s*[:=\-–👉➡]'
    r'|\b(?:routing\s*(?:no|num(?:ber)?)?|iban|swift(?:\s*code)?|sort\s*code|ifsc|bsb)\b'
    r'|\b(?:name|holder)\s*[:=\-–👉➡]\s*[A-Za-z]'
    r')',
    re.I
)
_KNOWN_PROVIDER_RE = re.compile(
    r'\b(?:'
    r'opay|palmpay|palm\s*pay|moniepoint|kuda|paystack|flutterwave|chipper(?:\s*cash)?|fairmoney|alat|'
    r'gtbank|gtb|first\s*bank|firstbank|access\s*bank|zenith(?:\s*bank)?|uba|united\s*bank\s*for\s*africa|'
    r'fidelity(?:\s*bank)?|union\s*bank|sterling(?:\s*bank)?|wema(?:\s*bank)?|polaris(?:\s*bank)?|'
    r'keystone(?:\s*bank)?|stanbic(?:\s*ibtc)?|fcmb|ecobank|jaiz(?:\s*bank)?|providus(?:\s*bank)?|'
    r'taj\s*bank|tajbank|lotus\s*bank|vfd(?:\s*mfb)?|titan\s*trust|parallex|suntrust|premium\s*trust|'
    r'optimus\s*bank|signature\s*bank|paga|nomba|paycom|rubies|sparkle|mintyn|monnify|quickteller|'
    r'(?:[A-Za-z]+\s+){0,2}(?:mfb|microfinance(?:\s*bank)?)|'
    r'mtn\s*momo|telecel\s*cash|vodafone\s*cash|airteltigo|m-?pesa|'
    r'paypal|cashapp|cash\s*app|zelle|venmo|skrill|neteller|revolut|wise\s*(?:bank|account|transfer|pay|id)|wise\.com|binance\s*pay|bybit\s*(?:id|uid|pay)'
    r')\b',
    re.I
)
_PAYMENT_HEADER_RE = re.compile(
    r'\b(?:account|acct|bank|payment|deposit|transfer|wallet|crypto|payout|receiving)\b',
    re.I
)
_HEADER_CUE_RE = re.compile(
    r'\b(?:details?|info|information|method|address|account|here|below|send\s+(?:payment|money|funds|to)|pay\s+(?:to|via|here)|transfer\s+to|deposit\s+(?:to|into))\b|[:👉👇➡]',
    re.I
)
_NON_NAME_WORD_RE = re.compile(
    r'\b(?:click|tap|join|win|winnings|dm|pm|inbox|message|screenshot|proof|receipt|promocode|promo|code|signal|mines|traps|time|vip|channel|admin|support|send|transfer|after|done|note|create|register|open|link|http|https|am|pm)\b',
    re.I
)


def _has_crypto_address(line):
    if not line:
        return False
    if _ETH_ADDR_RE.search(line) or _TON_ADDR_RE.search(line) or _LTC_ADDR_RE.search(line) or _IBAN_RE.search(line):
        return True
    for m in _BTC_ADDR_RE.finditer(line):
        tok = m.group(0)
        if any(c.isdigit() for c in tok):
            return True
    for m in _TRON_ADDR_RE.finditer(line):
        tok = m.group(0)
        if any(c.isdigit() for c in tok):
            return True
    if _CRYPTO_LABEL_RE.search(line):
        for m in _BASE58_CANDIDATE_RE.finditer(line):
            tok = m.group(0)
            if any(c.isdigit() for c in tok) and any(c.isupper() for c in tok) and any(c.islower() for c in tok):
                return True
    return False


def _has_url_or_mention(line):
    low = (line or "").lower()
    return ("http://" in low or "https://" in low or "t.me/" in low or bool(re.search(r'(?<!\w)@[A-Za-z0-9_]{3,}', line or "")))


def _extract_account_digit_groups(line):
    clean = re.sub(r'\b\d{1,2}:\d{2}(?:\s*[ap]m)?\b', ' ', line or '', flags=re.I)
    clean = re.sub(r'(?:whatsapp|call|hotline|phone|tel|contact)\s*[:\-–👉➡]?\s*\+?(?:\d[\s\-\(\)]?){7,16}', ' ', clean, flags=re.I)
    clean = re.sub(r'\+\d{1,3}(?:[\s\-]?\d){7,14}', ' ', clean)
    if re.search(r'\d+,\d{3}', clean):
        return []
    matches = []
    for m in re.finditer(r'(?<![\d-])(?:\d[\s\-]?){8,20}(?!\d)', clean):
        digits = re.sub(r'\D', '', m.group(0))
        if 8 <= len(digits) <= 20:
            matches.append(digits)
    return matches


def _is_account_number_line(line):
    stripped = (line or "").strip()
    if not stripped or _has_url_or_mention(stripped):
        return False
    if re.search(r'(?:whatsapp|call|hotline|phone|tel|contact)\s*[:\-–👉➡]|\+\d{1,3}[\s\-]', stripped, re.I):
        return False
    if _NON_NAME_WORD_RE.search(stripped) and not _PAYMENT_FIELD_LABEL_RE.search(stripped):
        return False
    groups = _extract_account_digit_groups(stripped)
    if not groups:
        return False
    word_count = len(stripped.split())
    return word_count <= 5


def _is_provider_payment_line(line):
    stripped = (line or "").strip()
    if not stripped:
        return False
    if not _KNOWN_PROVIDER_RE.search(stripped):
        return False
    digits = _extract_account_digit_groups(stripped)
    if digits:
        return True
    if re.search(r'[:=\-–👉➡$@]|paypal\.me/', stripped, re.I):
        return True
    if any(p in stripped for p in ('!', '?')):
        return False
    # Short standalone bank/provider line (e.g. "Opay", "Access Bank")
    return len(stripped.split()) <= 4 and not _has_url_or_mention(stripped)


def _is_strong_payment_line(line):
    stripped = (line or "").strip()
    if not stripped:
        return False
    if _has_crypto_address(stripped):
        return True
    if _ACCT_NON_PAYMENT_PHRASE_RE.search(stripped) and not _extract_account_digit_groups(stripped):
        return False
    if _PAYMENT_FIELD_LABEL_RE.search(stripped):
        return True
    if _KNOWN_PROVIDER_RE.search(stripped):
        if _extract_account_digit_groups(stripped) or re.search(r'[:=\-–👉➡$@]|paypal\.me/', stripped, re.I):
            return True
    if _CRYPTO_LABEL_RE.search(stripped) and (
        re.search(r'[:=\-–👉➡]\s*[A-Za-z0-9]{6,}', stripped)
        or _extract_account_digit_groups(stripped)
    ):
        return True
    return False


def _is_payment_header_or_provider(line):
    stripped = (line or "").strip()
    if not stripped or _has_url_or_mention(stripped):
        return False
    if _ACCT_NON_PAYMENT_PHRASE_RE.search(stripped):
        return False
    if _is_provider_payment_line(stripped):
        return True
    if len(stripped.split()) <= 7 and _PAYMENT_HEADER_RE.search(stripped) and _HEADER_CUE_RE.search(stripped):
        return True
    if len(stripped.split()) <= 4 and _CRYPTO_LABEL_RE.search(stripped) and (':' in stripped or len(stripped.split()) <= 3):
        return True
    return False


def _is_account_name_continuation(line):
    stripped = (line or "").strip()
    if not stripped or _has_url_or_mention(stripped):
        return False
    if any(ch in stripped for ch in ('?', '!', 'http', '@', '$', '₦')):
        return False
    if _NON_NAME_WORD_RE.search(stripped):
        return False
    cleaned = re.sub(r'^(?:account\s*name|acct\s*name|name|holder)\s*[:=\-–👉➡]*\s*', '', stripped, flags=re.I).strip()
    words = [w for w in re.split(r'\s+', cleaned) if w]
    if not (1 <= len(words) <= 5):
        return False
    alpha_chars = sum(1 for c in cleaned if c.isalpha())
    digit_chars = sum(1 for c in cleaned if c.isdigit())
    return alpha_chars >= 4 and digit_chars == 0


def _peek_next_nonempty(lines, start_idx, max_blank_skip=1):
    blanks = 0
    j = start_idx
    while j < len(lines):
        if lines[j].strip():
            return j, lines[j]
        blanks += 1
        if blanks > max_blank_skip:
            return None, ""
        j += 1
    return None, ""


def _peek_window_nonempty(lines, start_idx, count=2, max_blank_skip=1):
    items = []
    blanks = 0
    j = start_idx
    while j < len(lines) and len(items) < count:
        if lines[j].strip():
            items.append((j, lines[j]))
            blanks = 0
        else:
            blanks += 1
            if blanks > max_blank_skip:
                break
        j += 1
    return items


def process_payment_details(text, user_data):
    """Detect contiguous bank/account/crypto blocks and strip or replace them cleanly."""
    if not text or not isinstance(user_data, dict):
        return text

    lines = text.splitlines()
    blocks = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        starts_block = _is_strong_payment_line(stripped)
        if not starts_block:
            win = _peek_window_nonempty(lines, i + 1, count=2, max_blank_skip=1)
            win_texts = [t.strip() for _, t in win]
            if _is_payment_header_or_provider(stripped):
                if any(
                    _is_strong_payment_line(wt)
                    or _is_account_number_line(wt)
                    or _is_provider_payment_line(wt)
                    for wt in win_texts
                ):
                    starts_block = True
            elif _is_account_number_line(stripped):
                if any(
                    _is_provider_payment_line(wt)
                    or _is_strong_payment_line(wt)
                    or _is_payment_header_or_provider(wt)
                    for wt in win_texts
                ):
                    starts_block = True
            elif _is_account_name_continuation(stripped) and len(win_texts) >= 2:
                has_num = any(_is_account_number_line(wt) for wt in win_texts)
                has_prov = any(_is_provider_payment_line(wt) or _is_strong_payment_line(wt) for wt in win_texts)
                if has_num and has_prov:
                    starts_block = True

        if not starts_block:
            i += 1
            continue

        block_start = i
        block_end = i
        j = i + 1
        while j < n:
            cur = lines[j].strip()
            if not cur:
                nxt_idx, nxt_line = _peek_next_nonempty(lines, j + 1, max_blank_skip=0)
                if nxt_line and (
                    _is_strong_payment_line(nxt_line)
                    or _is_account_number_line(nxt_line)
                    or _is_provider_payment_line(nxt_line)
                ):
                    block_end = nxt_idx
                    j = nxt_idx + 1
                    continue
                break

            if _has_url_or_mention(cur) and not _is_strong_payment_line(cur):
                break

            if (
                _is_strong_payment_line(cur)
                or _is_account_number_line(cur)
                or _is_payment_header_or_provider(cur)
                or _is_account_name_continuation(cur)
            ):
                block_end = j
                j += 1
                continue
            break

        if blocks and (block_start - blocks[-1][1] <= 2) and all(not lines[k].strip() for k in range(blocks[-1][1] + 1, block_start)):
            blocks[-1] = (blocks[-1][0], block_end)
        else:
            blocks.append((block_start, block_end))
        i = block_end + 1

    if not blocks:
        return text

    mode = str(user_data.get("payment_details_mode") or "strip").strip().lower()
    replacement_text = str(user_data.get("payment_replacement_text") or "").strip()
    use_replace = (mode == "replace" and bool(replacement_text))

    out_lines = []
    cursor = 0
    replaced_once = False
    for b_start, b_end in blocks:
        out_lines.extend(lines[cursor:b_start])
        if use_replace and not replaced_once:
            out_lines.extend(replacement_text.splitlines())
            replaced_once = True
        cursor = b_end + 1
    out_lines.extend(lines[cursor:])

    result = "\n".join(out_lines)
    result = re.sub(r'\n{3,}', '\n\n', result).strip()
    return result



async def ai_process_image(client, message, chat_id, user_data):
    mode = user_data.get("ai_watermark_mode", "off")
    target = user_data.get("ai_watermark_target", "")
    
    if mode == "off" or not target:
        return message.media
        
    import os
    import ast
    import re
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    from google import genai
    if not getattr(message, 'photo', None):
        return message.media

    file_size = getattr(message.file, 'size', 0)
    if file_size > 8 * 1024 * 1024:
        print(f"[Tenant {chat_id}] Photo exceeds 8MB ({file_size} bytes). Forwarding as-is to preserve memory.")
        return message.media

    from dotenv import load_dotenv
    load_dotenv('.env')
    api_key = os.getenv('GEMINI_API_KEY')
    if not api_key:
        print("No GEMINI_API_KEY found, skipping AI watermark.")
        return message.media
        
    temp_path = None
    out_path = None
    img = None
    preview = None
    try:
        print(f"[Tenant {chat_id}] Downloading image for AI watermark processing...")
        temp_path = await client.download_media(message, file=f"temp_{message.id}_{chat_id}.png")
        if not temp_path or not os.path.exists(temp_path):
            return message.media
            
        img = Image.open(temp_path).convert("RGB")
        width, height = img.size
        
        global _shared_genai_client
        if '_shared_genai_client' not in globals() or _shared_genai_client is None:
            _shared_genai_client = genai.Client(api_key=api_key)
        genai_client = _shared_genai_client
        
        prompt = f"Find the exact bounding box for the text block '{target}'. Return the coordinates as a JSON array [ymin, xmin, ymax, xmax] normalized to 1000 (where ymin is top, xmin is left, ymax is bottom, xmax is right). For horizontal text, xmax-xmin is usually much larger than ymax-ymin."
        
        # Downscale a copy to 768px for Gemini text detection to save 95% RAM
        preview = img.copy()
        preview.thumbnail((768, 768), Image.Resampling.LANCZOS)

        response = await asyncio.to_thread(
            genai_client.models.generate_content,
            model='gemini-2.5-flash',
            contents=[preview, prompt],
            config={
                "response_mime_type": "application/json"
            }
        )
        del preview
        preview = None
        
        try:
            import json
            raw_text = response.text.strip()
            del response
            if raw_text.startswith("```"):
                raw_text = raw_text.strip("`").removeprefix("json").strip()
                
            box = json.loads(raw_text)
            
            if isinstance(box, list) and len(box) > 0 and isinstance(box[0], dict) and "box_2d" in box[0]:
                box = box[0]["box_2d"]
                
            if isinstance(box, list) and len(box) == 4:
                val1, val2, val3, val4 = box
                if (val3 - val1) > (val4 - val2):
                    ymin, xmin, ymax, xmax = val2, val1, val4, val3
                else:
                    ymin, xmin, ymax, xmax = val1, val2, val3, val4
                    
                ymin, ymax = min(ymin, ymax), max(ymin, ymax)
                xmin, xmax = min(xmin, xmax), max(xmin, xmax)
            else:
                print(f"[Tenant {chat_id}] Invalid box format from Gemini: {box}")
                return message.media
            
            top = int(ymin * height / 1000)
            left = int(xmin * width / 1000)
            bottom = int(ymax * height / 1000)
            right = int(xmax * width / 1000)
            
            padding = 15
            left = max(0, left - padding)
            top = max(0, top - padding)
            right = min(width, right + padding)
            bottom = min(height, bottom + padding)
            
            if mode == "remove" or mode == "replace":
                sample_color = img.getpixel((max(0, left-2), max(0, top-2)))
                draw = ImageDraw.Draw(img)
                draw.rectangle([left, top, right, bottom], fill=sample_color)
                
            if mode == "replace":
                replacement_text = user_data.get("ai_watermark_replace", "")
                sample_color = img.getpixel((max(0, left-2), max(0, top-2)))
                draw = ImageDraw.Draw(img)
                draw.rectangle([left, top, right, bottom], fill=sample_color)
                
                if replacement_text:
                    font = None
                    try:
                        font = ImageFont.truetype("arial.ttf", size=int((bottom-top)*0.6))
                    except:
                        font = ImageFont.load_default()
                        
                    text_x = left + (right - left) // 2
                    text_y = top + (bottom - top) // 2
                    brightness = sum(sample_color) / 3
                    text_color = (0,0,0) if brightness > 128 else (255,255,255)
                    draw.text((text_x, text_y), replacement_text, fill=text_color, font=font, anchor="mm")
        except Exception as ex:
            print(f"[Tenant {chat_id}] Failed to parse Gemini response: {ex}")
            return message.media
                    
        out_path = f"processed_{message.id}_{chat_id}.png"
        img.save(out_path)
        print(f"[Tenant {chat_id}] AI Watermark processing complete.")
        return out_path
        
    except Exception as e:
        print(f"[Tenant {chat_id}] AI Watermark error: {e}")
        return message.media
    finally:
        if img:
            try: img.close()
            except: pass
        if preview:
            try: preview.close()
            except: pass
        if temp_path and os.path.exists(temp_path):
            try: os.remove(temp_path)
            except: pass
        trim_memory()



async def resolve_target_entity(client, target_raw):
    if not target_raw or not client:
        return None
    target_clean = str(target_raw).strip()
    if not target_clean:
        return None

    import re
    # 1. Private channel URL: t.me/c/1234567890/456 -> -1001234567890
    m_c = re.search(r't\.me/c/(\d+)', target_clean)
    if m_c:
        target_clean = f"-100{m_c.group(1)}"
    else:
        # Public channel URL: t.me/username -> @username
        m_pub = re.search(r't\.me/([a-zA-Z0-9_]+)', target_clean)
        if m_pub and not target_clean.startswith('t.me/+') and '/+' not in target_clean and '/joinchat/' not in target_clean:
            target_clean = f"@{m_pub.group(1)}"

    # 2. Positive digits >= 9 -> convert to -100 ID
    digits_only = target_clean.lstrip('-')
    if digits_only.isdigit() and len(digits_only) >= 9 and not target_clean.startswith('-100'):
        target_clean = f"-100{digits_only}"

    cache = getattr(client, '_channel_cache', {})

    # 3. Check client cache with variants
    variants = [target_clean, target_clean.lower()]
    if target_clean.startswith('@'):
        variants.append(target_clean.lstrip('@').lower())
    else:
        variants.append(f"@{target_clean.lower()}")

    try:
        t_int = int(target_clean)
        variants.append(t_int)
        if str(t_int).startswith('-100'):
            variants.append(int(str(t_int)[4:]))
            variants.append(str(t_int)[4:])
    except ValueError:
        pass

    for v in variants:
        if v in cache:
            return cache[v]

    # 4. Resolve via client.get_entity and cache it
    try:
        entity = None
        try:
            entity = await client.get_entity(int(target_clean))
        except ValueError:
            entity = await client.get_entity(target_clean)
        if entity:
            cache[target_clean] = entity
            cache[target_clean.lower()] = entity
            uname = getattr(entity, 'username', None)
            if uname:
                cache[uname.lower()] = entity
                cache[f"@{uname.lower()}"] = entity
            return entity
    except Exception as e:
        print(f"[TARGET RESOLVE] Notice: Could not resolve target {target_clean}: {e}")

    # 5. Fallback: return as int or string
    try:
        return int(target_clean)
    except ValueError:
        return target_clean


_signal_picker_state = {}


def _normalize_signal_text(text):
    if not text:
        return ""
    return re.sub(r'\s+', ' ', str(text).replace('\xa0', ' ')).strip().lower()


def is_mines_signal_post(raw_text, modified_text="", user_data=None):
    """Detect Mines signal posts automatically (or via optional custom keywords)."""
    candidates = [
        _normalize_signal_text(raw_text),
        _normalize_signal_text(modified_text),
    ]
    combined = " \n ".join(c for c in candidates if c)
    if not combined:
        return False

    if isinstance(user_data, dict):
        custom_kw = str(user_data.get("signal_image_keywords") or "").strip()
        if custom_kw:
            for raw_part in re.split(r'[\r\n,]+', custom_kw):
                kw = _normalize_signal_text(raw_part)
                if kw and kw in combined:
                    return True

    for norm in candidates:
        if not norm:
            continue
        if re.search(r'\bsignal\s+(?:on\s+)?mines\b', norm):
            return True
        if re.search(r'\bmines\s+signal\b', norm):
            return True
        has_mines_word = bool(re.search(r'\bmines\b', norm))
        has_set_mines = bool(re.search(r'\bset\s+mines\b', norm))
        has_trap_or_boxes = bool(
            re.search(r'\b(?:\d+\s*)?traps?\b', norm)
            or 'marked box' in norm
            or 'play time' in norm
            or 'take winnings' in norm
        )
        if has_set_mines and (has_trap_or_boxes or 'signal' in norm):
            return True
        if has_mines_word and ('signal' in norm or re.search(r'\b\d+\s*traps?\b', norm)) and (
            'play time' in norm or 'marked box' in norm or 'take winnings' in norm or has_set_mines
        ):
            return True
    return False


def select_signal_image_for_post(chat_id, user_data, profile_id="1"):
    """Select an image from the tenant profile's Mines signal image pool (non-repeating by default)."""
    from database_manager import resolve_signal_image_target
    if not isinstance(user_data, dict) or not user_data.get("signal_image_enabled", False):
        return None
    raw_images = user_data.get("signal_images") or []
    if not isinstance(raw_images, list) or not raw_images:
        return None

    candidates = []
    for item in raw_images:
        target = resolve_signal_image_target(chat_id, item)
        if target:
            candidates.append((str(item.get("id") or target), target))
    if not candidates:
        return None

    mode = str(user_data.get("signal_image_mode") or "random").strip().lower()
    pid = normalize_profile_id(profile_id)
    key = str(chat_id) if pid == "1" else f"{chat_id}:p{pid}"
    state = _signal_picker_state.setdefault(
        key,
        {"idx": int(user_data.get("signal_image_index", 0) or 0), "last_id": None}
    )

    if len(candidates) == 1:
        chosen_id, chosen_target = candidates[0]
        state["last_id"] = chosen_id
        state["idx"] = 0
        return chosen_target

    if mode == "sequence":
        idx = state["idx"] % len(candidates)
        chosen_id, chosen_target = candidates[idx]
        state["idx"] = (idx + 1) % len(candidates)
        state["last_id"] = chosen_id
        return chosen_target

    pool = [c[0] for c in candidates]
    target_map = {c[0]: c[1] for c in candidates}
    valid_ids = set(target_map.keys())

    known_ids = state.setdefault("known_ids", set())
    bag = [cid for cid in state.get("bag", []) if cid in valid_ids]
    new_ids = [cid for cid in pool if cid not in known_ids]
    if bag and new_ids:
        for nid in new_ids:
            bag.insert(random.randint(0, len(bag)), nid)

    if not bag:
        bag = list(pool)
        random.shuffle(bag)
        if len(bag) >= 2 and bag[0] == state.get("last_id"):
            swap_idx = random.randrange(1, len(bag))
            bag[0], bag[swap_idx] = bag[swap_idx], bag[0]

    chosen_id = bag.pop(0)
    state["bag"] = bag
    state["known_ids"] = valid_ids
    state["last_id"] = chosen_id
    return target_map[chosen_id]


async def execute_forward(message, chat_id, user_data, profile_id="1"):
    async with forward_semaphore:
        try:
            return await _do_execute_forward(message, chat_id, user_data, profile_id=profile_id)
        except Exception as e:
            print(f"[Tenant {chat_id}] Error in execute_forward: {type(e).__name__}: {e}")
            import traceback
            traceback.print_exc()

async def _do_execute_forward(message, chat_id, user_data, profile_id="1"):
    import os
    from database_manager import save_user_data

    pid = normalize_profile_id(profile_id)
    prof_tag = f"[Tenant {chat_id}][P{pid}]" if pid != "1" else f"[Tenant {chat_id}]"

    if isinstance(message, list):
        if not message:
            return
        msg = message[0]
    else:
        msg = message

    target_channels = user_data.get('targets', [])
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if pid == "1" and str(chat_id) == admin_id and not target_channels:
        env_targets = os.getenv("TARGET_CHANNELS") or os.getenv("TARGET_CHANNEL")
        if env_targets:
            target_channels = [t.strip() for t in env_targets.split(",") if t.strip()]
    target_channels = [str(t).strip() for t in target_channels if str(t).strip()]

    is_admin_tenant = (str(chat_id) == admin_id)
    try:
        toggles = (get_feature_toggles() or {}) if not is_admin_tenant else {}
    except Exception:
        toggles = {}

    def _feat_open(key, default_open=True):
        return is_admin_tenant or bool(toggles.get(key, default_open))

    if pid == "2" and not _feat_open("profiles_unlocked", True):
        print(f"{prof_tag} Multi-Profile locked by Admin. Halting Profile 2 forward.")
        return

    # --- VOICE NOTE FILTER ---
    if _feat_open("voice_filter_unlocked", True) and (getattr(msg, 'voice', None) or getattr(msg, 'audio', None)) and user_data.get('disable_voicenotes', False):
        print(f"[Tenant {chat_id}] Message is a voice note or audio file. Skipping due to settings.")
        return

    apply_cfg = dict(user_data or {})
    if not _feat_open("word_swap_unlocked", True):
        apply_cfg["text_swaps"] = {}
    if not _feat_open("link_rules_unlocked", True):
        apply_cfg["replace_all_links_with"] = ""
        apply_cfg["replace_all_usernames_with"] = ""
        apply_cfg["exclude_link_keywords"] = ""
        apply_cfg["link_rules"] = []
    if not _feat_open("payment_strip_unlocked", True):
        apply_cfg["strip_payment_details"] = False

    raw_msg_text = getattr(msg, 'text', '') or ''
    modified_text = apply_rules(raw_msg_text, apply_cfg)
    media_to_send = getattr(msg, 'media', None)
    
    client = active_clients.get(chat_id)
    if not client:
        print(f"[Tenant {chat_id}] Cannot forward: client not in active_clients.")
        return

    from telethon.tl.types import MessageMediaPhoto, MessageMediaDocument, MessageMediaWebPage
    is_photo = isinstance(media_to_send, MessageMediaPhoto)
    doc = getattr(msg, 'document', None) or (getattr(media_to_send, 'document', None) if isinstance(media_to_send, MessageMediaDocument) else None)
    doc_mime = str(getattr(doc, 'mime_type', '') or '').lower() if doc else ''
    is_video = getattr(message, 'video', None) is not None or (bool(doc) and doc_mime.startswith('video/'))

    signal_image_applied = False
    if _feat_open("signal_images_unlocked", True) and not is_video and is_mines_signal_post(raw_msg_text, modified_text, user_data):
        selected_signal_media = select_signal_image_for_post(chat_id, user_data, profile_id=pid)
        if selected_signal_media:
            signal_image_applied = True
            is_photo = True
            if not str(selected_signal_media).lower().startswith(("http://", "https://")) and os.path.exists(selected_signal_media):
                cache_key = f"{chat_id}_image_{selected_signal_media}"
                if cache_key in media_cache_memory:
                    media_to_send = media_cache_memory[cache_key]
                else:
                    media_to_send = selected_signal_media
            else:
                media_to_send = selected_signal_media
            print(f"[Tenant {chat_id}] Mines signal detected — replacing media with pool image: {selected_signal_media}")

    if not signal_image_applied and media_to_send:
        if is_photo:
            is_enabled = _feat_open("image_swap_unlocked", True) and user_data.get("image_override_enabled", True)
            if is_enabled and (user_data.get("image_swap_path", "").strip() or user_data.get("image_swap_url", "").strip()):
                image_swap_path = user_data.get("image_swap_path", "").strip()
                image_swap_url = user_data.get("image_swap_url", "").strip()

                if image_swap_path and os.path.exists(image_swap_path):
                    # Cache check
                    cache_key = f"{chat_id}_image_{image_swap_path}"
                    if cache_key in media_cache_memory:
                        media_to_send = media_cache_memory[cache_key]
                    else:
                        media_to_send = image_swap_path
                elif image_swap_url:
                    media_to_send = image_swap_url
            elif _feat_open("ai_watermark_unlocked", False):
                # If standard image override is OFF, process AI watermark if enabled
                mode = user_data.get("ai_watermark_mode", "off")
                if mode != "off":
                    media_to_send = await ai_process_image(client, message, chat_id, user_data)
                    
        elif is_video:
            is_vid_enabled = _feat_open("video_swap_unlocked", True) and user_data.get("video_override_enabled", True)
            if is_vid_enabled and (user_data.get("video_swap_path", "").strip() or user_data.get("video_swap_url", "").strip()):
                video_swap_path = user_data.get("video_swap_path", "").strip()
                video_swap_url = user_data.get("video_swap_url", "").strip()
                
                if video_swap_path and os.path.exists(video_swap_path):
                    cache_key = f"{chat_id}_video_{video_swap_path}"
                    if cache_key in media_cache_memory:
                        media_to_send = media_cache_memory[cache_key]
                    else:
                        media_to_send = video_swap_path
                elif video_swap_url:
                    media_to_send = video_swap_url
    
    smart_delay = _feat_open("smart_delay_unlocked", True) and user_data.get("smart_delay_enabled", False)
    if smart_delay:
        delay_seconds = random.randint(60, 180)
        print(f"[Tenant {chat_id}] Smart Delay: Waiting {delay_seconds} seconds before forwarding...")
        await asyncio.sleep(delay_seconds)
        
    downloaded_restricted_media = None
    
    # CTA Text Appender (PRO)
    # User accounts cannot send inline buttons, so we append them as formatted text
    if user_data.get("cta_buttons") and is_pro(chat_id):
        toggles = get_feature_toggles()
        if toggles.get("cta_buttons_unlocked", True):
            cta_text = "\n\n"
            for btn in user_data["cta_buttons"]:
                cta_text += f"🔗 **[{btn['text']}]({btn['url']})**\n"
            
            if modified_text:
                modified_text += cta_text
            else:
                if message.text:
                    modified_text = message.text + cta_text
                else:
                    modified_text = cta_text

    fwd_msg_id = getattr(msg, 'id', None)
    if fwd_msg_id:
        fwd_origin = get_canonical_id(getattr(msg, 'chat_id', None) or getattr(msg, 'peer_id', None))
        fwd_key = f"fwd_{chat_id}_p{pid}_{fwd_origin}_{fwd_msg_id}"
        if fwd_key in processed_messages_cache:
            if time.time() - processed_messages_cache[fwd_key] < 180:
                print(f"{prof_tag} Message {fwd_msg_id} was already forwarded to targets. Skipping duplicate.")
                return
        processed_messages_cache[fwd_key] = time.time()

    try:
        success = False
        orig_canonical = get_canonical_id(getattr(msg, 'chat_id', None) or getattr(msg, 'peer_id', None))
        seen_target_ids = set()
        for target in target_channels:
            target_clean = str(target).strip()
            if not target_clean:
                continue

            target_pre = get_canonical_id(target_clean)
            if target_pre and target_pre == orig_canonical:
                continue
            if target_pre and target_pre in seen_target_ids:
                continue

            t = await resolve_target_entity(client, target_clean)
            if t is None:
                continue

            # Loop guard & duplicate target guard
            t_canonical = get_canonical_id(t)
            if orig_canonical and t_canonical and t_canonical == orig_canonical:
                continue
            if t_canonical:
                if t_canonical in seen_target_ids:
                    print(f"[Tenant {chat_id}] Target {target} ({t_canonical}) already received this post. Skipping duplicate.")
                    continue
                seen_target_ids.add(t_canonical)
            if target_pre:
                seen_target_ids.add(target_pre)
                
            try:
                sent = None
                if media_to_send and not isinstance(media_to_send, MessageMediaWebPage):
                    if not signal_image_applied and media_to_send == getattr(msg, 'media', None):
                        if downloaded_restricted_media:
                            sent = await client.send_file(t, downloaded_restricted_media, caption=modified_text)
                        else:
                            try:
                                sent = await client.send_message(t, modified_text, file=msg)
                            except Exception as forward_err:
                                err_str = str(forward_err).lower()
                                if "protected chat" in err_str or "restricted" in err_str or "chatforwardsrestricted" in err_str:
                                    print(f"[Tenant {chat_id}] Source chat is restricted, preparing media download...")
                                    file_size = 0
                                    doc = getattr(msg, 'document', None)
                                    if doc:
                                        file_size = getattr(doc, 'size', 0)
                                    MAX_BYTES = 25 * 1024 * 1024  # 25MB safety limit
                                    if file_size > MAX_BYTES:
                                        print(f"[Tenant {chat_id}] Media is {file_size / (1024*1024):.1f}MB (over 25MB limit). Forwarding text only to prevent crash.")
                                        sent = await client.send_message(t, modified_text or "[Large Media Omitted]")
                                    else:
                                        try:
                                            async with restricted_download_semaphore:
                                                downloaded_restricted_media = await asyncio.wait_for(
                                                    client.download_media(msg, file=f"restricted_{msg.id}_{chat_id}"),
                                                    timeout=60
                                                )
                                            if downloaded_restricted_media and os.path.exists(downloaded_restricted_media):
                                                sent = await client.send_file(t, downloaded_restricted_media, caption=modified_text)
                                            else:
                                                raise forward_err
                                        except asyncio.TimeoutError:
                                            print(f"[Tenant {chat_id}] Media download timed out after 60s. Forwarding text fallback.")
                                            sent = await client.send_message(t, modified_text or "")
                                else:
                                    raise forward_err
                    else:
                        # Sending a local file or URL override
                        sent = await client.send_file(t, media_to_send, caption=modified_text)
                        # Cache the sent media so we don't upload the file again
                        if sent and sent.media and isinstance(media_to_send, str) and os.path.exists(media_to_send):
                            if len(media_cache_memory) > 25:
                                media_cache_memory.clear()
                            if is_photo:
                                media_cache_memory[f"{chat_id}_image_{media_to_send}"] = sent.media
                            elif is_video:
                                media_cache_memory[f"{chat_id}_video_{media_to_send}"] = sent.media
                else:
                    if modified_text:
                        sent = await client.send_message(t, modified_text, link_preview=True)
                
                # SAVE MAPPING FOR MIRROR DELETION
                if sent and getattr(sent, 'id', None):
                    try:
                        save_message_map(chat_id, msg.chat_id, msg.id, target, sent.id)
                    except Exception:
                        pass
                success = True
            except Exception as e:
                print(f"[Tenant {chat_id}] Failed to forward cleanly to {t}: {e}")
                # ONLY fallback if message was NOT sent at all
                if not sent and modified_text:
                    try:
                        sent = await client.send_message(t, modified_text)
                        if sent and getattr(sent, 'id', None):
                            try:
                                save_message_map(chat_id, msg.chat_id, msg.id, target, sent.id)
                            except Exception:
                                pass
                        success = True
                    except Exception as fallback_e:
                        print(f"[Tenant {chat_id}] Fallback failed for {t}: {fallback_e}")
                        
        if success:
            print(f"[Tenant {chat_id}] Message {getattr(msg, 'id', '')} forwarded successfully.")
            import datetime
            from database_manager import get_stats, save_stats
            today = str(datetime.date.today())
            stats = get_stats()

            if stats.get("date") != today:
                stats["today"] = 0
                stats["date"] = today
                
            stats["total"] = stats.get("total", 0) + 1
            stats["today"] = stats.get("today", 0) + 1
            
            save_stats(stats)
    finally:
        # Cleanup AI processed images
        if isinstance(media_to_send, str) and media_to_send.startswith("processed_") and os.path.exists(media_to_send):
            try:
                os.remove(media_to_send)
            except:
                pass
                
        # Cleanup restricted downloads
        if 'downloaded_restricted_media' in locals() and downloaded_restricted_media and os.path.exists(downloaded_restricted_media):
            try:
                os.remove(downloaded_restricted_media)
            except:
                pass

        trim_memory()


def _match_source_channel(source_channels, incoming_variants, incoming_uname, cache, incoming_str, chat_id):
    for src in source_channels:
        src_str = str(src).strip()
        if not src_str:
            continue

        # A) Direct ID match
        if src_str in incoming_variants or src_str.lstrip('-') in {v.lstrip('-') for v in incoming_variants}:
            print(f"[Tenant {chat_id}] [MATCH-ID] {src_str} matched {incoming_str}")
            return True

        # B) Match via entity cache
        src_lower = src_str.lower().strip()
        if src_lower in cache:
            resolved_id = cache[src_lower] if isinstance(cache[src_lower], int) else getattr(cache[src_lower], 'id', None)
            if resolved_id and (str(resolved_id) in incoming_variants or str(resolved_id).lstrip('-') in {v.lstrip('-') for v in incoming_variants}):
                print(f"[Tenant {chat_id}] [MATCH-CACHE] {src_str} ({resolved_id}) matched {incoming_str}")
                return True

        # C) Telegram URL / Invite Link
        m_c = re.search(r't\.me/c/(\d+)', src_str)
        if m_c:
            c_digits = m_c.group(1)
            c_full = f"-100{c_digits}"
            if c_full in incoming_variants or c_digits in incoming_variants:
                print(f"[Tenant {chat_id}] [MATCH-URL-C] {src_str} matched {incoming_str}")
                return True

        m_pub = re.search(r't\.me/([a-zA-Z0-9_]+)', src_str)
        if m_pub and not src_str.startswith('t.me/+') and '/+' not in src_str and '/joinchat/' not in src_str:
            extracted_uname = m_pub.group(1).lower()
            if incoming_uname and (extracted_uname == incoming_uname or f"@{extracted_uname}" == incoming_uname):
                print(f"[Tenant {chat_id}] [MATCH-URL-PUB] {src_str} matched @{incoming_uname}")
                return True

        # Known invite link for WP Community
        if '+vYdMOKg3Gl5hMTNk' in src_str or 'vYdMOKg3Gl5hMTNk' in src_str:
            if incoming_str in {'-1002257843688', '2257843688'}:
                print(f"[Tenant {chat_id}] [MATCH-INVITE-LINK] {src_str} matched {incoming_str}")
                return True

        # D) Username match
        src_uname = src_lower.lstrip('@')
        if incoming_uname and (src_uname == incoming_uname or src_lower == f"@{incoming_uname}"):
            print(f"[Tenant {chat_id}] [MATCH-USERNAME] {src_str} matched @{incoming_uname}")
            return True

    return False


async def handle_message(event, chat_id):
    print(f"[DEBUG-ALL-MESSAGES] Tenant {chat_id} received message from {event.chat_id}")
    from database_manager import save_user_data
    user_data = await asyncio.to_thread(get_user_data, chat_id)
    
    # --- PRO EXPIRATION KILL-SWITCH ---
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if str(chat_id) != admin_id:
        is_paused = user_data.get('pro_paused') or (user_data.get('pro_expired_at') and not user_data.get('is_pro'))
        if is_paused:
            print(f"[Tenant {chat_id}] FORWARDING FROZEN: PRO subscription expired. Message {event.message.id} dropped.")
            last_alert = user_data.get('last_freeze_notice_time', 0)
            if time.time() - last_alert > 43200:
                user_data['last_freeze_notice_time'] = time.time()
                await asyncio.to_thread(save_user_data, chat_id, user_data)
                from database_manager import send_telegram_alert
                freeze_msg = (
                    "⛔ <b>WP RELAY: FORWARDING PAUSED</b>\n\n"
                    "A new post was detected in your source channel, but <b>forwarding is currently halted</b> because your PRO subscription has expired.\n\n"
                    "All routing, anti-ban protection, and custom modifications are frozen.\n\n"
                    "👉 Contact Administrator @apklord55 to unpause your channels."
                )
                await asyncio.to_thread(send_telegram_alert, chat_id, freeze_msg, "💎 UNPAUSE FORWARDER ↗", "https://t.me/apklord55")
            return

    try:
        prof_toggles = get_feature_toggles() or {}
    except Exception:
        prof_toggles = {}
    active_pids = get_active_profile_ids(chat_id, user_data, toggles=prof_toggles)
    candidate_profiles = []
    target_clean_set = set()
    for pid in active_pids:
        pview = get_profile_view(user_data, pid)
        src_list = list(pview.get('sources', []) or [])
        tgt_list = list(pview.get('targets', []) or [])
        # If Admin has empty sources/targets in DB, fall back to .env (Profile 1 only)
        if pid == "1" and str(chat_id) == admin_id:
            if not src_list and os.getenv("SOURCE_CHANNELS"):
                src_list = [s.strip() for s in os.getenv("SOURCE_CHANNELS").split(",") if s.strip()]
            if not tgt_list and (os.getenv("TARGET_CHANNELS") or os.getenv("TARGET_CHANNEL")):
                env_targets = os.getenv("TARGET_CHANNELS") or os.getenv("TARGET_CHANNEL")
                tgt_list = [t.strip() for t in env_targets.split(",") if t.strip()]
            pview['sources'] = src_list
            pview['targets'] = tgt_list
        for t in tgt_list:
            ts = str(t).strip()
            if not ts:
                continue
            target_clean_set.add(ts)
            target_clean_set.add(ts.lstrip('-'))
            if ts.startswith('-100'):
                target_clean_set.add(ts[4:])
            elif ts.lstrip('-').isdigit():
                target_clean_set.add(f"-100{ts.lstrip('-')}")
        if src_list and tgt_list:
            candidate_profiles.append((pid, pview))

    if not candidate_profiles:
        return

    # Loop prevention: Ignore messages originating from any of the tenant's active target channels
    incoming_id = event.chat_id
    incoming_str = str(incoming_id)
    if incoming_str in target_clean_set or incoming_str.lstrip('-') in target_clean_set:
        return

    # Build all possible representations of the incoming channel ID
    incoming_variants = {incoming_str}
    if incoming_str.startswith('-100'):
        incoming_variants.add(incoming_str[4:])   # bare digits without -100
        incoming_variants.add(incoming_str[1:])   # without leading dash
    elif incoming_str.lstrip('-').isdigit():
        incoming_variants.add(f"-100{incoming_str.lstrip('-')}")  # add -100 prefix

    # Retrieve incoming username
    incoming_uname = None
    if hasattr(event, 'chat') and event.chat and getattr(event.chat, 'username', None):
        incoming_uname = event.chat.username.lower()
    else:
        try:
            c_obj = await event.get_chat()
            if c_obj and getattr(c_obj, 'username', None):
                incoming_uname = c_obj.username.lower()
        except Exception:
            pass

    client = active_clients.get(chat_id)
    cache = getattr(client, '_channel_cache', {}) if client else {}

    matched_pid = None
    matched_view = None
    for pid, pview in candidate_profiles:
        if _match_source_channel(pview.get('sources', []), incoming_variants, incoming_uname, cache, incoming_str, chat_id):
            matched_pid = pid
            matched_view = pview
            break

    if not matched_pid or not matched_view:
        return
        
    msg_id = getattr(event.message, 'id', None)
    if msg_id and is_duplicate_message(chat_id, event.chat_id, msg_id):
        print(f"[Tenant {chat_id}] Ignoring DUPLICATE message {msg_id} from {event.chat_id}")
        return

    prof_label = get_profile_name(user_data, matched_pid)
    print(f"[Tenant {chat_id}][Profile:{prof_label}] Received message from source: {event.chat_id}")
    
    drip_interval = matched_view.get("drip_interval", 0)
    in_sleep = is_in_sleep_mode(matched_view)
    
    if (drip_interval and drip_interval > 0) or in_sleep:
        queue = list(matched_view.get("drip_queue", []) or [])
        if any(item.get("msg_id") == event.message.id and get_canonical_id(item.get("source_chat_id")) == get_canonical_id(event.chat_id) for item in queue):
            print(f"[Tenant {chat_id}][Profile:{prof_label}] Message {event.message.id} is already in drip queue. Skipping duplicate queueing.")
            return

        preview = event.message.text[:50] + "..." if event.message.text else "[Media/No Text]"
        queue.append({
            "msg_id": event.message.id, 
            "source_chat_id": event.chat_id,
            "preview": preview,
            "added_at": time.time()
        })
        await asyncio.to_thread(update_profile_fields, chat_id, matched_pid, {"drip_queue": queue})
        reason = "Sleep Mode" if in_sleep else "Drip Posting"
        print(f"[Tenant {chat_id}][Profile:{prof_label}] Message queued for {reason}. (Queue size: {len(queue)})")
        return

    await execute_forward(event.message, chat_id, matched_view, profile_id=matched_pid)
        
import uuid
import signal

INSTANCE_ID = str(uuid.uuid4())[:8]

async def acquire_or_wait_leader_lock():
    try:
        from database_manager import supabase
        if not supabase:
            return True
        for attempt in range(6):
            try:
                res = await asyncio.to_thread(lambda: supabase.table('platform_state').select('value').eq('key', 'forwarder_leader').execute())
                if res.data:
                    leader = res.data[0].get('value', {})
                    last_seen = leader.get('timestamp', 0)
                    other_instance = leader.get('instance_id')
                    if other_instance and other_instance != INSTANCE_ID and (time.time() - last_seen < 15):
                        print(f"[LEADER LOCK] Old instance {other_instance} still active ({int(time.time() - last_seen)}s ago). Waiting for graceful shutdown...")
                        await asyncio.sleep(5)
                        continue
                await asyncio.to_thread(lambda: supabase.table('platform_state').upsert({
                    'key': 'forwarder_leader',
                    'value': {'instance_id': INSTANCE_ID, 'timestamp': time.time()}
                }).execute())
                print(f"[LEADER LOCK] Acquired leadership as instance {INSTANCE_ID}.")
                return True
            except Exception as e:
                print(f"[LEADER LOCK] Check attempt error: {e}")
                await asyncio.sleep(3)
    except Exception as outer_e:
        print(f"[LEADER LOCK] Exception: {outer_e}")
    return True

async def update_leader_lock():
    try:
        from database_manager import supabase
        if supabase:
            await asyncio.to_thread(lambda: supabase.table('platform_state').upsert({
                'key': 'forwarder_leader',
                'value': {'instance_id': INSTANCE_ID, 'timestamp': time.time()}
            }).execute())
    except Exception:
        pass

async def graceful_shutdown():
    print("[SHUTDOWN] Gracefully disconnecting all Telegram sessions...")
    for cid, client in list(active_clients.items()):
        try:
            await client.disconnect()
        except Exception:
            pass
    active_clients.clear()

async def monitor_users():
    print(f"Starting Multi-Tenant Forwarding Engine [{INSTANCE_ID}]...")
    try:
        with open('status.json', 'w') as f:
            json.dump({"last_seen": time.time(), "status": "starting", "instance_id": INSTANCE_ID}, f)
    except Exception:
        pass
    await acquire_or_wait_leader_lock()
    try:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, lambda: asyncio.create_task(graceful_shutdown()))
            except (NotImplementedError, AttributeError):
                pass
    except Exception:
        pass

    last_leader_update = 0
    last_mem_trim = time.time()

    while True:
        try:
            if time.time() - last_leader_update >= 15:
                last_leader_update = time.time()
                await update_leader_lock()

            # 1. Write the main heartbeat so the bot knows the engine is alive
            with open('status.json', 'w') as f:
                json.dump({"last_seen": time.time(), "status": "online"}, f)
                
            # 2. Check all tenants
            all_users = await asyncio.to_thread(get_all_users)
            
            from database_manager import save_user_data
                        # Process Drip Queues
            for chat_id, client in list(active_clients.items()):
                udata = await asyncio.to_thread(get_user_data, chat_id)
                
                # Process Manual Extract Requests
                extract_url = udata.get("manual_extract_url")
                if extract_url:
                    udata["manual_extract_url"] = ""
                    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
                    if str(chat_id) != admin_id and (udata.get('pro_paused') or (udata.get('pro_expired_at') and not udata.get('is_pro'))):
                        udata["manual_extract_result"] = "❌ PRO Subscription Expired. Feature paused until renewed. Contact @apklord55."
                        await asyncio.to_thread(save_user_data, chat_id, udata)
                        continue
                    try:
                        import re
                        m_priv = re.search(r't\.me/c/(\d+)/(\d+)', extract_url)
                        m_pub = re.search(r't\.me/([a-zA-Z0-9_]+)/(\d+)', extract_url)
                        
                        group_id = None
                        msg_id = None
                        if m_priv:
                            group_id = int("-100" + m_priv.group(1))
                            msg_id = int(m_priv.group(2))
                        elif m_pub:
                            group_id = m_pub.group(1)
                            msg_id = int(m_pub.group(2))
                            
                        if group_id and msg_id:
                            msgs = await client.get_messages(group_id, ids=[msg_id])
                            if msgs and msgs[0]:
                                msg_obj = msgs[0]
                                text = msg_obj.text or ""
                                media_path = ""
                                limit_msg = ""
                                
                                user_is_pro = is_pro(chat_id) or str(chat_id) == str(os.getenv("ADMIN_ID", "")).strip()
                                
                                if msg_obj.media:
                                    can_download = True
                                    is_vid = bool(msg_obj.video or getattr(msg_obj, 'video_note', None) or (getattr(msg_obj, 'document', None) and getattr(msg_obj.document, 'mime_type', '').startswith('video/')))
                                    
                                    import datetime
                                    today_str = datetime.date.today().isoformat()
                                    
                                    if is_vid:
                                        # Strict 1 video per day to preserve server bandwidth
                                        last_vid_date = udata.get("manual_video_date", "")
                                        vid_count = udata.get("manual_video_count", 0)
                                        if last_vid_date != today_str:
                                            vid_count = 0
                                            udata["manual_video_date"] = today_str
                                            
                                        if vid_count >= 1:
                                            can_download = False
                                            limit_msg = "\n\n⚠️ **Notice:** Daily bandwidth limit reached (1/1 video per day). Video was not extracted."
                                        else:
                                            vid_count += 1
                                            udata["manual_video_count"] = vid_count
                                            limit_msg = "\n\n*(Daily server bandwidth: Video 1/1)*"
                                    elif not user_is_pro:
                                        # Free tier image/doc limit
                                        last_date = udata.get("manual_extract_date", "")
                                        extract_count = udata.get("manual_extract_count", 0)
                                        if last_date != today_str:
                                            extract_count = 0
                                            udata["manual_extract_date"] = today_str
                                        
                                        if extract_count >= 5:
                                            can_download = False
                                            limit_msg = "\n\n⚠️ **Notice:** Daily free limit reached (5/5). Upgrade to PRO 💎 for unlimited extractions."
                                        else:
                                            extract_count += 1
                                            udata["manual_extract_count"] = extract_count
                                            limit_msg = f"\n\n*(Daily free tier: {extract_count}/5)*"
                                    
                                    if can_download:
                                        try:
                                            os.makedirs("temp_extract", exist_ok=True)
                                            dest_prefix = f"temp_extract/extract_{chat_id}_{msg_id}"
                                            downloaded = await client.download_media(msg_obj, file=dest_prefix)
                                            if downloaded and os.path.exists(downloaded):
                                                media_path = downloaded
                                        except Exception as down_err:
                                            print(f"[Tenant {chat_id}] Media download error: {down_err}")
                                            if is_vid:
                                                udata["manual_video_count"] = max(0, vid_count - 1)
                                            limit_msg = f"\n\n⚠️ **Notice:** Failed to download media: {str(down_err)}"
                                        
                                udata["manual_extract_result"] = f"**Raw Extracted Output:**\n\n{text}{limit_msg}".strip()
                                udata["manual_extract_media"] = media_path or ""
                            else:
                                udata["manual_extract_result"] = "❌ Could not find that message."
                        else:
                            udata["manual_extract_result"] = "❌ Invalid link format."
                    except Exception as e:
                        udata["manual_extract_result"] = f"❌ Error extracting: {str(e)}"
                    await asyncio.to_thread(save_user_data, chat_id, udata)
                    continue

                try:
                    tick_toggles = get_feature_toggles() or {}
                except Exception:
                    tick_toggles = {}
                for pid in get_active_profile_ids(chat_id, udata, toggles=tick_toggles):
                    pview = get_profile_view(udata, pid)
                    prof_tag = f"[Tenant {chat_id}][P{pid}]" if pid != "1" else f"[Tenant {chat_id}]"

                    interval = pview.get("drip_interval", 0)
                    queue = list(pview.get("drip_queue", []) or [])
                    
                    if queue and not is_in_sleep_mode(pview):
                        admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
                        if str(chat_id) != admin_id and (udata.get('pro_paused') or (udata.get('pro_expired_at') and not udata.get('is_pro'))):
                            continue
                        last_drip = pview.get("last_drip_time", 0)
                        
                        # interval is stored in seconds directly
                        eff_interval = interval if interval > 0 else 2
                        
                        if time.time() - last_drip >= eff_interval:
                            item = queue.pop(0)
                            now_drip = time.time()
                            pview["last_drip_time"] = now_drip
                            pview["drip_queue"] = queue
                            await asyncio.to_thread(update_profile_fields, chat_id, pid, {"last_drip_time": now_drip, "drip_queue": queue})
                            
                            print(f"{prof_tag} Popping queued message {item['msg_id']}...")
                            try:
                                msgs = await client.get_messages(item["source_chat_id"], ids=item["msg_id"])
                                if msgs:
                                    asyncio.create_task(execute_forward(msgs, chat_id, pview, profile_id=pid))
                            except Exception as e:
                                print(f"{prof_tag} Failed to fetch queued message: {e}")

                    # --- Process Pending Manual Wipes ---
                    pending_wipe = pview.get("pending_wipe")
                    if pending_wipe:
                        print(f"{prof_tag} Executing wipe: {pending_wipe}")
                        targets = pview.get("targets", [])
                        for t in targets:
                            try:
                                tc = int(t) if str(t).lstrip("-").isdigit() else t
                                if pending_wipe == "10":
                                    msgs_list = await client.get_messages(tc, limit=10)
                                    if msgs_list:
                                        await client.delete_messages(tc, [m.id for m in msgs_list])
                                elif pending_wipe == "50":
                                    msgs_list = await client.get_messages(tc, limit=50)
                                    if msgs_list:
                                        await client.delete_messages(tc, [m.id for m in msgs_list])
                                elif pending_wipe == "today":
                                    import datetime
                                    today_start = datetime.datetime.now(datetime.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
                                    ids_to_del = []
                                    async for msg in client.iter_messages(tc, limit=100):
                                        if msg.date and msg.date >= today_start:
                                            ids_to_del.append(msg.id)
                                        else:
                                            break
                                    for i in range(0, len(ids_to_del), 100):
                                        await client.delete_messages(tc, ids_to_del[i:i+100])
                                print(f"{prof_tag} Wipe '{pending_wipe}' done for {tc}")
                            except Exception as e:
                                print(f"{prof_tag} Wipe failed for {t}: {e}")
                        await asyncio.to_thread(update_profile_fields, chat_id, pid, {"pending_wipe": None})
                        trim_memory()

                    # --- Process Auto-Delete Rolling Window ---
                    auto_limit = pview.get("auto_delete_limit", 0)
                    if auto_limit > 0:
                        last_clean = pview.get("last_auto_clean", 0)
                        if time.time() - last_clean > 300:
                            targets = pview.get("targets", [])
                            for t in targets:
                                try:
                                    tc = int(t) if str(t).lstrip("-").isdigit() else t
                                    ids_to_del = []
                                    count = 0
                                    max_fetch = min(auto_limit + 100, 200)
                                    async for msg in client.iter_messages(tc, limit=max_fetch):
                                        count += 1
                                        if count > auto_limit:
                                            ids_to_del.append(msg.id)
                                    for i in range(0, len(ids_to_del), 100):
                                        await client.delete_messages(tc, ids_to_del[i:i+100])
                                    if ids_to_del:
                                        print(f"{prof_tag} Auto-deleted {len(ids_to_del)} old msgs in {tc}")
                                except Exception as e:
                                    print(f"{prof_tag} Auto-delete failed for {t}: {e}")
                            await asyncio.to_thread(update_profile_fields, chat_id, pid, {"last_auto_clean": time.time()})
                            trim_memory()

            # Start new clients
            for chat_id in all_users:
                user_data = await asyncio.to_thread(get_user_data, chat_id)
                session_str = user_data.get("session_string", "")
                
                if session_str and chat_id not in active_clients:
                    if time.time() < tenant_cooldowns.get(chat_id, 0):
                        continue
                    print(f"Booting Engine for Tenant {chat_id}...")
                    try:
                        api_id = user_data.get("api_id")
                        api_hash = user_data.get("api_hash")
                        client = TelegramClient(StringSession(session_str), api_id, api_hash)
                        await client.connect()
                        
                        # Populate entity cache to make -100 IDs work for both sources and targets
                        try:
                            print(f"[Tenant {chat_id}] Fetching dialogs to populate entity cache...")
                            dialogs = await client.get_dialogs(limit=50)
                            cache = {}
                            for d in dialogs:
                                cache[d.id] = d.entity
                                d_str = str(d.id)
                                cache[d_str] = d.entity
                                cache[d_str.lstrip('-')] = d.entity
                                if d_str.startswith('-100'):
                                    cache[int(d_str[4:])] = d.entity
                                    cache[d_str[4:]] = d.entity
                                uname = getattr(d.entity, 'username', None)
                                if uname:
                                    cache[uname.lower()] = d.entity
                                    cache[f"@{uname.lower()}"] = d.entity
                            client._channel_cache = cache
                            del dialogs
                            trim_memory()
                        except Exception as e:
                            print(f"[Tenant {chat_id}] Failed to fetch dialogs: {e}")
                            
                        # CRITICAL: Properly remove ALL existing handlers to prevent stacking
                        for cb, ev in list(client.list_event_handlers()):
                            client.remove_event_handler(cb, ev)
                        
                        def _make_msg_handler(cid):
                            async def _msg_handler(e):
                                await handle_message(e, cid)
                            return _msg_handler

                        client.add_event_handler(
                            _make_msg_handler(chat_id),
                            events.NewMessage()
                        )
                        active_clients[chat_id] = client
                        print(f"✅ Engine ONLINE for Tenant {chat_id}")
                    except (AuthKeyUnregisteredError, AuthKeyInvalidError,
                            SessionRevokedError, SessionExpiredError, UserDeactivatedBanError) as e:
                        print(f"[Tenant {chat_id}] ⚠️ SESSION REVOKED: {e}. Pausing client.")
                        try: await client.disconnect()
                        except: pass
                        active_clients.pop(chat_id, None)
                        # Set 5-min retry cooldown in memory so we don't spam reconnect
                        tenant_cooldowns[chat_id] = time.time() + 300
                        try:
                            from database_manager import send_telegram_alert
                            msg = (
                                "⚠️ <b>Account Disconnected!</b>\n\n"
                                "Your Telegram session was logged out or revoked from outside the bot "
                                "(e.g. you logged out on your phone or Telegram revoked your session).\n\n"
                                "Your forwarding engine has been paused.\n\n"
                                "👉 Please open the bot or mini app to reconnect your account."
                            )
                            send_telegram_alert(chat_id, msg)
                        except Exception as notify_err:
                            print(f"[Tenant {chat_id}] Failed to notify: {notify_err}")
                    except Exception as e:
                        err_str = str(type(e).__name__).lower() + str(e).lower()
                        is_session_error = any(x in err_str for x in [
                            "authkey", "session", "revoked", "expired", "deactivated",
                            "banned", "unregistered", "invalid", "struct", "unpack"
                        ])
                        if is_session_error:
                            print(f"[Tenant {chat_id}] ⚠️ SESSION ERROR on boot: {type(e).__name__}: {e}. Pausing client.")
                            try: await client.disconnect()
                            except: pass
                            active_clients.pop(chat_id, None)
                            tenant_cooldowns[chat_id] = time.time() + 300
                            try:
                                from database_manager import send_telegram_alert
                                msg = (
                                    "⚠️ <b>Account Disconnected!</b>\n\n"
                                    "Your Telegram session had a connection error.\n\n"
                                    "Your forwarding engine has been paused.\n\n"
                                    "👉 Please reconnect your account if this persists."
                                )
                                send_telegram_alert(chat_id, msg)
                            except Exception as notify_err:
                                print(f"[Tenant {chat_id}] Failed to notify: {notify_err}")
                        else:
                            print(f"❌ Failed to boot engine for {chat_id}: {type(e).__name__}: {e}")

            # Stop disconnected clients + Health check for revoked sessions
            for chat_id in list(active_clients.keys()):
                client = active_clients[chat_id]
                user_data = await asyncio.to_thread(get_user_data, chat_id)

                # Proactive ping every 60 seconds — catches revoked sessions
                # even when TCP connection still appears open
                last_ping = getattr(client, '_last_ping', 0)
                if time.time() - last_ping > 60:
                    client._last_ping = time.time()
                    try:
                        await client.get_me()
                    except (AuthKeyUnregisteredError, AuthKeyInvalidError,
                            SessionRevokedError, SessionExpiredError, UserDeactivatedBanError) as e:
                        print(f"[Tenant {chat_id}] ⚠️ SESSION DEAD (ping): {e}")
                        try: await client.disconnect()
                        except: pass
                        active_clients.pop(chat_id, None)
                        tenant_cooldowns[chat_id] = time.time() + 300
                        try:
                            from database_manager import send_telegram_alert
                            msg = (
                                "⚠️ <b>Account Disconnected!</b>\n\n"
                                "Your Telegram session was disconnected.\n\n"
                                "👉 Please open the bot or mini app to reconnect."
                            )
                            send_telegram_alert(chat_id, msg)
                        except Exception as notify_err:
                            print(f"[Tenant {chat_id}] Failed to notify: {notify_err}")
                        continue
                    except (asyncio.CancelledError, Exception):
                        pass  # Other ping errors (network, timeout, cancellation) are non-fatal

                if not user_data.get("session_string"):
                    print(f"Shutting down Engine for Tenant {chat_id}...")
                    client = active_clients.pop(chat_id)
                    await client.disconnect()

        except Exception as e:
            print(f"Error in monitor loop: {e}")

        if time.time() - last_mem_trim >= 30:
            last_mem_trim = time.time()
            trim_memory()

        await asyncio.sleep(8)

if __name__ == '__main__':
    asyncio.run(monitor_users())




