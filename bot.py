import sys
import asyncio
import os
import json
import random
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

import discord
from aiohttp import ClientSession, ClientTimeout

print("== Relay starting ==", flush=True)

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

DEFAULT_CONFIG = {
    "bot_token": "",
    "groq_api_key": "",
    "groq_model": "llama-3.3-70b-versatile",
    "owner_ids": [],
    "mod_role_id": 0,
    "admin_role_id": 0,
    "modlog_channel_id": 0,
    "chat_temperature": 0.85,
    "action_temperature": 0.1,
    "automod_enabled": False,
    "automod_ignore_channels": [],
    "automod_max_action": "timeout",
    "automod_timeout_minutes": 10,
    "automod_log_only": False,
    "base_prompt": (
        "You're the AI voice of this Discord server. Casual, sharp, a little dry humor, never robotic. "
        "Keep replies short unless the question actually needs depth. Never say you're an AI or a language "
        "model, never break character."
    ),
}


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "w") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2)
        print(f"[boot] FATAL: no config.json found, created one at {CONFIG_PATH} — fill it in and restart", flush=True)
        sys.exit(1)
    with open(CONFIG_PATH) as f:
        cfg = json.load(f)
    for key, val in DEFAULT_CONFIG.items():
        cfg.setdefault(key, val)
    return cfg


CONFIG = load_config()

if not CONFIG["bot_token"]:
    print("[boot] FATAL: bot_token missing in config.json", flush=True)
    sys.exit(1)
if not CONFIG["groq_api_key"]:
    print("[boot] WARNING: groq_api_key missing in config.json, AI features disabled", flush=True)

BOT_TOKEN    = CONFIG["bot_token"]
GROQ_API_KEY = CONFIG["groq_api_key"]
GROQ_MODEL   = CONFIG["groq_model"]

MASTER_IDS      = set(CONFIG["owner_ids"])
MOD_ROLE_ID     = int(CONFIG["mod_role_id"])
ADMIN_ROLE_ID   = int(CONFIG["admin_role_id"])
MODLOG_CHANNEL  = int(CONFIG["modlog_channel_id"])
CHAT_TEMP       = float(CONFIG["chat_temperature"])
ACTION_TEMP     = float(CONFIG["action_temperature"])
BASE_PROMPT     = CONFIG["base_prompt"]

AUTOMOD_ENABLED  = bool(CONFIG["automod_enabled"])
AUTOMOD_IGNORE   = {int(c) for c in CONFIG["automod_ignore_channels"]}
AUTOMOD_CAP      = CONFIG["automod_max_action"]
AUTOMOD_TIMEOUT  = int(CONFIG["automod_timeout_minutes"])
AUTOMOD_LOG_ONLY = bool(CONFIG["automod_log_only"])
AUTOMOD_LADDER   = ["none", "delete", "warn", "timeout", "kick", "ban"]

intents = discord.Intents.default()
intents.message_content = True
intents.messages = True
intents.dm_messages = True
intents.members = True

client = discord.Client(intents=intents)

PermTier = {"MEMBER": 0, "MODERATOR": 1, "ADMIN": 2, "OWNER": 3}

EMBED_COLOR = discord.Color.from_rgb(88, 101, 242)

ACTION_PROMPT = """
You are an action parser for a Discord bot. Extract the requested moderation/utility action from a message and return ONLY valid JSON, no explanation, no markdown, no backticks.

Actions:
- ban: {"action":"ban","target_name":"<name or id>","reason":"<reason or null>"}
- kick: {"action":"kick","target_name":"<name or id>","reason":"<reason or null>"}
- mute: {"action":"mute","target_name":"<name or id>","reason":"<reason or null>"}
- unmute: {"action":"unmute","target_name":"<name or id>"}
- timeout: {"action":"timeout","target_name":"<name or id>","minutes":<number>,"reason":"<reason or null>"}
- warn: {"action":"warn","target_name":"<name or id>","reason":"<reason or null>"}
- unban: {"action":"unban","target_id":"<user id as string>"}
- purge: {"action":"purge","amount":<1-1000>}
- lock: {"action":"lock","channel_name":"<channel name or null>"}
- unlock: {"action":"unlock","channel_name":"<channel name or null>"}
- slowmode: {"action":"slowmode","channel_name":"<channel name or null>","seconds":<0-21600>}
- role_give: {"action":"role_give","target_name":"<name or id>","role_name":"<role name>"}
- dm: {"action":"dm","target_name":"<name or id>","message":"<exact message to send>"}
- announce: {"action":"announce","message":"<text>","ping":"everyone|here|none","channel_id":"<optional channel id>"}
- schedule: {"action":"schedule","delay_minutes":<number>,"inner":{<any action object above, minus "schedule" itself>}}
- nickname_set: {"action":"nickname_set","target_name":"<name or id>","nickname":"<new nickname or null to reset>"}
- channel_rename: {"action":"channel_rename","channel_name":"<channel name or null for current>","new_name":"<new name>"}
- channel_perms: {"action":"channel_perms","channel_name":"<channel name or null for current>","target_name":"<role/member name or 'everyone'>","permission":"<discord permission key, e.g. send_messages, view_channel, speak, attach_files>","value":true|false|null}
- role_create: {"action":"role_create","role_name":"<name>","color":"<hex like #58656F or null>","hoist":true|false,"mentionable":true|false,"permissions":{"<perm_key>":true|false}}
- role_edit: {"action":"role_edit","role_name":"<name>","new_name":"<new name or null>","color":"<hex or null>","hoist":true|false|null,"mentionable":true|false|null,"permissions":{"<perm_key>":true|false}}
- role_delete: {"action":"role_delete","role_name":"<name>"}
- category_create: {"action":"category_create","name":"<name>"}
- category_delete: {"action":"category_delete","name":"<name>"}
- channel_create: {"action":"channel_create","name":"<name>","type":"text|voice|forum|stage","category":"<category name or null>","topic":"<optional topic or null>","nsfw":true|false,"slowmode":<seconds or null>}
- channel_delete: {"action":"channel_delete","channel_name":"<name>"}
- channel_move: {"action":"channel_move","channel_name":"<name>","category":"<category name, or 'none' to pull it out of any category>"}
- bot_invite: {"action":"bot_invite","bot_id":"<application/client id>","permissions":{"<perm_key>":true}}
- audit_log: {"action":"audit_log","limit":<1-50>,"filter_action":"<optional keyword like ban/kick/channel or null>"}
- server_rename: {"action":"server_rename","new_name":"<name>"}
- none: {"action":"none"}

Output format:
- For a single-step request, return one JSON object: {"action": "...", ...}
- For a multi-step request (anything that needs more than one action to fully satisfy), return a JSON array of action objects, in the exact order they should execute: [{"action": "...", ...}, {"action": "...", ...}]
- Never mix — either one object or one array, nothing else, no markdown, no backticks, no explanation

Rules:
- Regular chat or questions that aren't an instruction to do something -> {"action":"none"}
- Only extract action(s) if the message is clearly asking the bot to do something
- target_name should be whatever name, mention, or id was given; "me" refers to whoever sent the message
- If the user asks for something to happen later / in X minutes / in an hour, wrap it in "schedule" with the real action as "inner" (schedule only supports one inner action, so for a scheduled multi-step request pick the single most important step)
- channel_perms value should be null when the user wants the permission reset/synced instead of explicitly allowed or denied
- permission keys everywhere are discord.py Permissions attribute names: administrator, manage_guild, manage_roles, manage_channels, manage_messages, manage_nicknames, kick_members, ban_members, moderate_members, mention_everyone, mute_members, deafen_members, move_members, view_channel, send_messages, connect, speak, create_instant_invite, attach_files, embed_links, add_reactions
- default channel_create type to "text" if not specified
- when creating a channel that belongs in a category you're also creating in this same plan, put category_create earlier in the array so the category exists by the time channel_create runs, and use the exact same category name string in both
- when the user asks for a role with specific permissions and to be given it, use role_create followed by role_give in the same plan
- be generous about breaking a big vague request into a full, sensible plan rather than doing the bare minimum. Example: "set up a gaming server" should produce something like: category_create "INFORMATION" -> channel_create "rules"/"announcements" in it -> category_create "TEXT CHANNELS" -> channel_create "general"/"clips"/"looking-for-group" in it -> category_create "VOICE CHANNELS" -> channel_create voice type "General"/"Gaming 1"/"Gaming 2" in it -> role_create for a couple of sensible roles like "Member"/"Looking For Group". Use your judgment on scale and naming based on what they actually asked for
"""

AUTOMOD_PROMPT = """
You are an automod classifier for a Discord server. Read the message and decide whether it breaks server rules: spam, hate speech/slurs, harassment, NSFW content, scam or phishing links, raid behavior, or mention/caps spam. Return ONLY valid JSON, no explanation, no markdown, no backticks.

Format: {"violate":true|false,"category":"spam|hate|harassment|nsfw|scam|raid|other|none","severity":<1-5>,"action":"delete|warn|timeout|kick|ban|none"}

Rules:
- severity 1-2 (minor): action should be "delete" or "warn" at most
- severity 3 (moderate): "timeout" is appropriate
- severity 4-5 (severe: slurs, threats, doxxing, csam references, scam/phishing, raid coordination): "kick" or "ban"
- Normal conversation, jokes, mild swearing between friends, or venting -> violate:false, action:"none"
- Be conservative. False positives on real members are worse than missing a borderline case
"""

_http_session: Optional[ClientSession] = None
_case_log: list = []
_case_seq = 0
_scheduled_tasks: list = []


async def get_http_session() -> ClientSession:
    global _http_session
    if _http_session is None or _http_session.closed:
        _http_session = ClientSession(timeout=ClientTimeout(total=10))
    return _http_session


async def close_http_session():
    global _http_session
    if _http_session and not _http_session.closed:
        await _http_session.close()
        _http_session = None


def get_user_tier(member: discord.Member) -> int:
    if member.id in MASTER_IDS:
        return PermTier["OWNER"]
    roles = {r.id for r in member.roles}
    if ADMIN_ROLE_ID and ADMIN_ROLE_ID in roles:
        return PermTier["ADMIN"]
    if MOD_ROLE_ID and MOD_ROLE_ID in roles:
        return PermTier["MODERATOR"]
    return PermTier["MEMBER"]


def has_tier(member: discord.Member, required: int) -> bool:
    return get_user_tier(member) >= required


def resolve_member(guild: discord.Guild, query: str) -> Optional[discord.Member]:
    if not query:
        return None
    cleaned = str(query).strip().lstrip("<@!").rstrip(">")
    if cleaned.isdigit():
        m = guild.get_member(int(cleaned))
        if m:
            return m
    low = cleaned.lower()
    for m in guild.members:
        if low in (m.name.lower(), m.display_name.lower(), (m.global_name or "").lower()):
            return m
    for m in guild.members:
        if low in m.name.lower() or low in m.display_name.lower() or low in (m.global_name or "").lower():
            return m
    return None


def resolve_channel(guild: discord.Guild, query: str):
    if not query:
        return None
    cleaned = str(query).strip().lstrip("<#").rstrip(">")
    if cleaned.isdigit():
        c = guild.get_channel(int(cleaned))
        if c and not isinstance(c, discord.CategoryChannel):
            return c
    low = cleaned.lower()
    channels = [c for c in guild.channels if not isinstance(c, discord.CategoryChannel)]
    for c in channels:
        if c.name.lower() == low:
            return c
    for c in channels:
        if low in c.name.lower():
            return c
    return None


def resolve_role(guild: discord.Guild, query: str) -> Optional[discord.Role]:
    if not query:
        return None
    cleaned = str(query).strip().lstrip("<@&").rstrip(">")
    if cleaned.isdigit():
        r = guild.get_role(int(cleaned))
        if r:
            return r
    low = cleaned.lower()
    for r in guild.roles:
        if r.name.lower() == low:
            return r
    for r in guild.roles:
        if low in r.name.lower():
            return r
    return None


def resolve_category(guild: discord.Guild, query: str) -> Optional[discord.CategoryChannel]:
    if not query:
        return None
    cleaned = str(query).strip()
    if cleaned.isdigit():
        c = guild.get_channel(int(cleaned))
        if isinstance(c, discord.CategoryChannel):
            return c
    low = cleaned.lower()
    for c in guild.categories:
        if c.name.lower() == low:
            return c
    for c in guild.categories:
        if low in c.name.lower():
            return c
    return None


def make_embed(title: str = None, description: str = None, color: discord.Color = None) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=color or EMBED_COLOR, timestamp=datetime.now(timezone.utc))


def apply_perm_dict(perms: discord.Permissions, updates: dict) -> list:
    bad = []
    for key, val in updates.items():
        if val is None:
            continue
        try:
            setattr(perms, key, bool(val))
        except AttributeError:
            bad.append(key)
    return bad


async def log_case(guild: discord.Guild, target, moderator, action: str, reason: str, case_id: int):
    if not MODLOG_CHANNEL:
        return
    ch = guild.get_channel(MODLOG_CHANNEL)
    if not ch:
        return
    embed = make_embed(title=f"Mod | {action}")
    embed.add_field(name="User", value=f"{target.mention} ({target.id})" if hasattr(target, "mention") else str(target), inline=True)
    embed.add_field(name="Moderator", value=moderator.mention if hasattr(moderator, "mention") else str(moderator), inline=True)
    embed.add_field(name="Reason", value=reason or "No reason", inline=False)
    embed.set_footer(text=f"Case #{case_id}")
    try:
        await ch.send(embed=embed)
    except Exception:
        pass


def new_case(user_id: int, moderator_id: int, kind: str, reason: str) -> int:
    global _case_seq
    _case_seq += 1
    _case_log.append({"id": _case_seq, "user_id": user_id, "moderator_id": moderator_id, "type": kind, "reason": reason})
    return _case_seq


async def _fetch_groq(messages: list, temperature: float = 0.85, max_tokens: int = 512) -> Optional[str]:
    if not GROQ_API_KEY:
        return None
    try:
        session = await get_http_session()
        payload = {"model": GROQ_MODEL, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        async with session.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
            json=payload,
        ) as resp:
            if resp.status != 200:
                print(f"[Groq] {resp.status}: {await resp.text()}", flush=True)
                return None
            data = await resp.json()
            return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        print(f"[Groq] error: {e}", flush=True)
        return None


async def query_ai(user_message: str, username: str, user_id: int, message: discord.Message = None) -> Optional[str]:
    messages = [{"role": "system", "content": BASE_PROMPT.strip()}]

    if message and message.reference:
        try:
            replied = await message.channel.fetch_message(message.reference.message_id)
            if replied and replied.content:
                role = "assistant" if replied.author.id == client.user.id else "user"
                content = replied.content if role == "assistant" else f"[Context — {replied.author.display_name}]: {replied.content}"
                messages.append({"role": role, "content": content})
        except Exception:
            pass

    if not user_message.strip():
        user_message = "(just pinged you with no message, say something short and casual)"

    messages.append({"role": "user", "content": f"{username} (ID: {user_id}) says: {user_message}"})
    return await _fetch_groq(messages, temperature=CHAT_TEMP, max_tokens=512)


async def parse_action(content: str) -> list:
    raw = await _fetch_groq(
        [{"role": "system", "content": ACTION_PROMPT}, {"role": "user", "content": content}],
        temperature=ACTION_TEMP,
        max_tokens=1500,
    )
    if not raw:
        return []
    try:
        cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(cleaned)
    except Exception as e:
        print(f"[action] parse failed: {e} | raw: {raw}", flush=True)
        return []

    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return []

    return [step for step in parsed if isinstance(step, dict) and step.get("action") not in (None, "none")]


ACTION_TIER_REQUIREMENT = {
    "channel_rename": PermTier["ADMIN"],
    "channel_perms": PermTier["ADMIN"],
    "role_create": PermTier["ADMIN"],
    "role_edit": PermTier["ADMIN"],
    "role_delete": PermTier["ADMIN"],
    "category_create": PermTier["ADMIN"],
    "category_delete": PermTier["ADMIN"],
    "channel_create": PermTier["ADMIN"],
    "channel_delete": PermTier["ADMIN"],
    "channel_move": PermTier["ADMIN"],
    "bot_invite": PermTier["OWNER"],
    "audit_log": PermTier["ADMIN"],
    "server_rename": PermTier["OWNER"],
}


async def execute_action(action: dict, guild: discord.Guild, channel: discord.TextChannel, requester: discord.Member) -> str:
    kind = action.get("action", "none")

    required_tier = ACTION_TIER_REQUIREMENT.get(kind, PermTier["MODERATOR"])
    if not has_tier(requester, required_tier):
        tier_name = next(name for name, val in PermTier.items() if val == required_tier)
        return f"That needs {tier_name.title()} permissions."

    if str(action.get("target_name", "")).strip().lower() in ("me", "myself", "i"):
        action["target_name"] = str(requester.id)

    if kind in ("ban", "kick", "mute", "unmute", "warn", "timeout", "role_give", "nickname_set"):
        target = resolve_member(guild, action.get("target_name", ""))
        if not target:
            return f"Couldn't find member: `{action.get('target_name')}`"
        reason = action.get("reason") or f"Requested by {requester.display_name}"

        if kind == "ban":
            try:
                await target.ban(reason=reason)
                case_id = new_case(target.id, requester.id, "ban", reason)
                await log_case(guild, target, requester, "Ban", reason, case_id)
                return f"Banned {target.mention}. Reason: {reason}"
            except discord.Forbidden:
                return f"Missing permissions to ban {target.mention}."

        if kind == "kick":
            try:
                await target.kick(reason=reason)
                case_id = new_case(target.id, requester.id, "kick", reason)
                await log_case(guild, target, requester, "Kick", reason, case_id)
                return f"Kicked {target.mention}. Reason: {reason}"
            except discord.Forbidden:
                return f"Missing permissions to kick {target.mention}."

        if kind == "mute":
            role = discord.utils.get(guild.roles, name="Muted")
            if not role:
                try:
                    role = await guild.create_role(name="Muted", reason="Muted role")
                    for ch in guild.channels:
                        try:
                            await ch.set_permissions(role, send_messages=False, add_reactions=False, speak=False)
                        except Exception:
                            pass
                except Exception:
                    return "Couldn't create a muted role."
            if role in target.roles:
                return f"{target.mention} is already muted."
            await target.add_roles(role, reason=reason)
            case_id = new_case(target.id, requester.id, "mute", reason)
            await log_case(guild, target, requester, "Mute", reason, case_id)
            return f"Muted {target.mention}."

        if kind == "unmute":
            role = discord.utils.get(guild.roles, name="Muted")
            if role and role in target.roles:
                await target.remove_roles(role)
            await log_case(guild, target, requester, "Unmute", "Mute removed", new_case(target.id, requester.id, "unmute", ""))
            return f"Unmuted {target.mention}."

        if kind == "warn":
            case_id = new_case(target.id, requester.id, "warn", reason)
            count = sum(1 for c in _case_log if c["user_id"] == target.id and c["type"] == "warn")
            try:
                await target.send(f"You have been warned in **{guild.name}**.\nReason: {reason}\nTotal warnings: {count}")
            except Exception:
                pass
            await log_case(guild, target, requester, "Warn", reason, case_id)
            return f"Warned {target.mention}. ({count} total)"

        if kind == "timeout":
            minutes = int(action.get("minutes", 10))
            try:
                await target.timeout(timedelta(minutes=minutes), reason=reason)
                case_id = new_case(target.id, requester.id, "timeout", reason)
                await log_case(guild, target, requester, f"Timeout ({minutes}m)", reason, case_id)
                return f"Timed out {target.mention} for {minutes} minute(s). Reason: {reason}"
            except discord.Forbidden:
                return f"Missing permissions to timeout {target.mention}."

        if kind == "role_give":
            role = resolve_role(guild, action.get("role_name", ""))
            if not role:
                return f"Role not found: `{action.get('role_name')}`"
            if role in target.roles:
                await target.remove_roles(role)
                return f"Removed {role.mention} from {target.mention}."
            await target.add_roles(role)
            return f"Added {role.mention} to {target.mention}."

        if kind == "nickname_set":
            new_nick = action.get("nickname") or None
            try:
                await target.edit(nick=new_nick, reason=f"Requested by {requester.display_name}")
                return f"Nickname for {target.mention} set to `{new_nick or target.name}`."
            except discord.Forbidden:
                return f"Missing permissions to change {target.mention}'s nickname."

    if kind == "unban":
        try:
            user = await client.fetch_user(int(action.get("target_id", 0)))
            await guild.unban(user)
            await log_case(guild, user, requester, "Unban", "Unbanned", new_case(user.id, requester.id, "unban", ""))
            return f"Unbanned {user.mention}."
        except Exception as e:
            return f"Unban failed: {e}"

    if kind == "dm":
        target = resolve_member(guild, action.get("target_name", ""))
        if not target:
            return f"Couldn't find member: `{action.get('target_name')}`"
        try:
            await target.send(action.get("message", ""))
            return f"DM sent to {target.mention}."
        except discord.Forbidden:
            return f"{target.mention} has DMs closed."

    if kind == "announce":
        text = action.get("message", "")
        ping = action.get("ping", "none")
        ch_id = action.get("channel_id")
        target_ch = guild.get_channel(int(ch_id)) if ch_id else channel
        prefix = {"everyone": "@everyone", "here": "@here"}.get(ping, "")
        embed = make_embed(description=text)
        await target_ch.send(content=prefix or None, embed=embed)
        return f"Announcement sent to {target_ch.mention}."

    if kind == "purge":
        amount = min(max(int(action.get("amount", 10)), 1), 1000)
        deleted = await channel.purge(limit=amount)
        return f"Purged {len(deleted)} messages."

    if kind == "slowmode":
        seconds = max(0, min(int(action.get("seconds", 0)), 21600))
        target_ch = resolve_channel(guild, action.get("channel_name")) if action.get("channel_name") else channel
        if not target_ch:
            return f"Channel not found: `{action.get('channel_name')}`"
        await target_ch.edit(slowmode_delay=seconds)
        return f"Slowmode set to {seconds}s in {target_ch.mention}."

    if kind == "lock":
        target_ch = resolve_channel(guild, action.get("channel_name")) if action.get("channel_name") else channel
        if not target_ch:
            return f"Channel not found: `{action.get('channel_name')}`"
        ow = target_ch.overwrites_for(guild.default_role)
        ow.send_messages = False
        await target_ch.set_permissions(guild.default_role, overwrite=ow)
        return f"Locked {target_ch.mention}."

    if kind == "unlock":
        target_ch = resolve_channel(guild, action.get("channel_name")) if action.get("channel_name") else channel
        if not target_ch:
            return f"Channel not found: `{action.get('channel_name')}`"
        ow = target_ch.overwrites_for(guild.default_role)
        ow.send_messages = None
        await target_ch.set_permissions(guild.default_role, overwrite=ow)
        return f"Unlocked {target_ch.mention}."

    if kind == "schedule":
        delay = float(action.get("delay_minutes", 1)) * 60
        inner = action.get("inner")
        if not inner:
            return "No inner action specified."

        async def _run():
            await asyncio.sleep(delay)
            try:
                result = await execute_action(inner, guild, channel, requester)
                await channel.send(f"Scheduled action ran: {result}")
            except Exception as e:
                print(f"[schedule] failed: {e}", flush=True)

        task = asyncio.create_task(_run())
        _scheduled_tasks.append(task)
        return f"Scheduled `{inner.get('action')}` in {action.get('delay_minutes')} minute(s)."

    if kind == "channel_rename":
        target_ch = resolve_channel(guild, action.get("channel_name")) if action.get("channel_name") else channel
        if not target_ch:
            return f"Channel not found: `{action.get('channel_name')}`"
        new_name = action.get("new_name", "")
        if not new_name:
            return "No new channel name given."
        old_name = target_ch.name
        try:
            await target_ch.edit(name=new_name, reason=f"Requested by {requester.display_name}")
            return f"Renamed #{old_name} to #{target_ch.name}."
        except discord.Forbidden:
            return f"Missing permissions to rename {target_ch.mention}."

    if kind == "channel_perms":
        target_ch = resolve_channel(guild, action.get("channel_name")) if action.get("channel_name") else channel
        if not target_ch:
            return f"Channel not found: `{action.get('channel_name')}`"
        perm_name = action.get("permission", "")
        entity_query = (action.get("target_name") or "everyone").strip()
        if entity_query.lower() in ("everyone", "@everyone", "here"):
            entity = guild.default_role
        else:
            entity = resolve_role(guild, entity_query) or resolve_member(guild, entity_query)
        if not entity:
            return f"Couldn't find role/member: `{entity_query}`"
        value = action.get("value")
        overwrite = target_ch.overwrites_for(entity)
        try:
            setattr(overwrite, perm_name, value)
        except (AttributeError, TypeError):
            return f"Unknown permission: `{perm_name}`"
        try:
            await target_ch.set_permissions(entity, overwrite=overwrite, reason=f"Requested by {requester.display_name}")
        except discord.Forbidden:
            return f"Missing permissions to edit {target_ch.mention}."
        state = "reset" if value is None else ("allowed" if value else "denied")
        who = entity.mention if hasattr(entity, "mention") else str(entity)
        return f"{perm_name} {state} for {who} in {target_ch.mention}."

    if kind == "role_create":
        role_name = action.get("role_name", "")
        if not role_name:
            return "No role name given."
        color_hex = action.get("color")
        try:
            color = discord.Color.from_str(color_hex) if color_hex else discord.Color.default()
        except ValueError:
            color = discord.Color.default()
        perms = discord.Permissions.none()
        bad_perms = apply_perm_dict(perms, action.get("permissions") or {})
        try:
            role = await guild.create_role(
                name=role_name,
                color=color,
                hoist=bool(action.get("hoist", False)),
                mentionable=bool(action.get("mentionable", False)),
                permissions=perms,
                reason=f"Requested by {requester.display_name}",
            )
            msg = f"Created role {role.mention}."
            if bad_perms:
                msg += f" (unknown perms ignored: {', '.join(bad_perms)})"
            return msg
        except discord.Forbidden:
            return "Missing permissions to create roles."

    if kind == "role_edit":
        role = resolve_role(guild, action.get("role_name", ""))
        if not role:
            return f"Role not found: `{action.get('role_name')}`"
        if role.id == guild.default_role.id or role.managed:
            return f"Can't edit {role.mention}."
        if role >= guild.me.top_role:
            return f"My top role is below {role.mention}, can't touch it."
        edit_kwargs = {}
        if action.get("new_name"):
            edit_kwargs["name"] = action["new_name"]
        if action.get("color"):
            try:
                edit_kwargs["colour"] = discord.Color.from_str(action["color"])
            except ValueError:
                pass
        if action.get("hoist") is not None:
            edit_kwargs["hoist"] = bool(action["hoist"])
        if action.get("mentionable") is not None:
            edit_kwargs["mentionable"] = bool(action["mentionable"])
        bad_perms = []
        perm_updates = action.get("permissions") or {}
        if perm_updates:
            perms = role.permissions
            bad_perms = apply_perm_dict(perms, perm_updates)
            edit_kwargs["permissions"] = perms
        if not edit_kwargs:
            return "Nothing to change."
        try:
            await role.edit(reason=f"Requested by {requester.display_name}", **edit_kwargs)
            msg = f"Updated {role.mention}."
            if bad_perms:
                msg += f" (unknown perms ignored: {', '.join(bad_perms)})"
            return msg
        except discord.Forbidden:
            return f"Missing permissions to edit {role.mention}."

    if kind == "role_delete":
        role = resolve_role(guild, action.get("role_name", ""))
        if not role:
            return f"Role not found: `{action.get('role_name')}`"
        if role.id == guild.default_role.id or role.managed:
            return f"Can't delete {role.mention}."
        if role.id in (MOD_ROLE_ID, ADMIN_ROLE_ID):
            return f"{role.mention} is a protected staff role."
        if role >= guild.me.top_role:
            return f"My top role is below {role.mention}, can't touch it."
        try:
            name = role.name
            await role.delete(reason=f"Requested by {requester.display_name}")
            return f"Deleted role **{name}**."
        except discord.Forbidden:
            return f"Missing permissions to delete {role.mention}."

    if kind == "category_create":
        cat_name = action.get("name", "")
        if not cat_name:
            return "No category name given."
        try:
            category = await guild.create_category(name=cat_name, reason=f"Requested by {requester.display_name}")
            return f"Created category **{category.name}**."
        except discord.Forbidden:
            return "Missing permissions to create categories."

    if kind == "category_delete":
        category = resolve_category(guild, action.get("name", ""))
        if not category:
            return f"Category not found: `{action.get('name')}`"
        if category.channels:
            return f"**{category.name}** still has {len(category.channels)} channel(s) in it, move or delete those first."
        try:
            name = category.name
            await category.delete(reason=f"Requested by {requester.display_name}")
            return f"Deleted category **{name}**."
        except discord.Forbidden:
            return "Missing permissions to delete categories."

    if kind == "channel_create":
        ch_name = action.get("name", "")
        if not ch_name:
            return "No channel name given."
        ch_type = (action.get("type") or "text").lower()
        factory_name = {
            "text": "create_text_channel",
            "voice": "create_voice_channel",
            "forum": "create_forum",
            "stage": "create_stage_channel",
        }.get(ch_type, "create_text_channel")
        factory = getattr(guild, factory_name)
        category = resolve_category(guild, action.get("category")) if action.get("category") else None
        new_ch_kwargs = {"name": ch_name, "reason": f"Requested by {requester.display_name}"}
        if category:
            new_ch_kwargs["category"] = category
        if ch_type == "text":
            if action.get("topic"):
                new_ch_kwargs["topic"] = action["topic"]
            if action.get("nsfw") is not None:
                new_ch_kwargs["nsfw"] = bool(action["nsfw"])
            if action.get("slowmode") is not None:
                new_ch_kwargs["slowmode_delay"] = max(0, min(int(action["slowmode"]), 21600))
        try:
            new_ch = await factory(**new_ch_kwargs)
            return f"Created {getattr(new_ch, 'mention', new_ch.name)}."
        except discord.Forbidden:
            return "Missing permissions to create channels."
        except TypeError as e:
            return f"Bad channel config: {e}"

    if kind == "channel_delete":
        target_ch = resolve_channel(guild, action.get("channel_name", ""))
        if not target_ch:
            cat = resolve_category(guild, action.get("channel_name", ""))
            if cat:
                return f"**{cat.name}** is a category, use category_delete for that."
            return f"Channel not found: `{action.get('channel_name')}`"
        try:
            name = target_ch.name
            await target_ch.delete(reason=f"Requested by {requester.display_name}")
            return f"Deleted channel #{name}."
        except discord.Forbidden:
            return f"Missing permissions to delete {target_ch.mention}."

    if kind == "channel_move":
        target_ch = resolve_channel(guild, action.get("channel_name", ""))
        if not target_ch:
            return f"Channel not found: `{action.get('channel_name')}`"
        cat_query = (action.get("category") or "").strip()
        if not cat_query or cat_query.lower() in ("none", "root", "top"):
            try:
                await target_ch.edit(category=None, reason=f"Requested by {requester.display_name}")
                return f"Moved {target_ch.mention} out of its category."
            except discord.Forbidden:
                return f"Missing permissions to move {target_ch.mention}."
        category = resolve_category(guild, cat_query)
        if not category:
            return f"Category not found: `{cat_query}`"
        try:
            await target_ch.edit(category=category, reason=f"Requested by {requester.display_name}")
            return f"Moved {target_ch.mention} into **{category.name}**."
        except discord.Forbidden:
            return f"Missing permissions to move {target_ch.mention}."

    if kind == "bot_invite":
        app_id = str(action.get("bot_id", "")).strip()
        if not app_id.isdigit():
            return "Need the bot's application/client ID — a bot can't add another bot on its own, only a human clicking an OAuth link can authorize that."
        perms = discord.Permissions.none()
        apply_perm_dict(perms, action.get("permissions") or {"administrator": True})
        url = (
            f"https://discord.com/oauth2/authorize?client_id={app_id}"
            f"&permissions={perms.value}&scope=bot%20applications.commands&guild_id={guild.id}"
        )
        return f"Invite link, someone with **Manage Server** needs to open and authorize it: {url}"

    if kind == "audit_log":
        limit = min(max(int(action.get("limit", 10)), 1), 50)
        filter_action = (action.get("filter_action") or "").lower()
        lines = []
        try:
            async for entry in guild.audit_logs(limit=100):
                if filter_action and filter_action not in str(entry.action).lower():
                    continue
                lines.append(f"`{entry.action}` — {entry.user} → {entry.target} ({entry.created_at.strftime('%Y-%m-%d %H:%M')})")
                if len(lines) >= limit:
                    break
        except discord.Forbidden:
            return "Missing permissions to view audit logs."
        if not lines:
            return "No matching audit log entries."
        embed = make_embed(title="Audit Log")
        embed.description = "\n".join(lines)
        await channel.send(embed=embed)
        return f"Showed last {len(lines)} audit log entr{'y' if len(lines) == 1 else 'ies'}."

    if kind == "server_rename":
        new_name = action.get("new_name", "")
        if not new_name:
            return "No new server name given."
        try:
            await guild.edit(name=new_name, reason=f"Requested by {requester.display_name}")
            return f"Server renamed to **{new_name}**."
        except discord.Forbidden:
            return "Missing permissions to rename the server."

    return f"Unknown action: `{kind}`"


async def moderate_message(message: discord.Message) -> bool:
    if not AUTOMOD_ENABLED or not GROQ_API_KEY:
        return False
    if message.channel.id in AUTOMOD_IGNORE:
        return False
    if has_tier(message.author, PermTier["MODERATOR"]):
        return False
    content = message.content
    if len(content) < 2:
        return False

    raw = await _fetch_groq(
        [{"role": "system", "content": AUTOMOD_PROMPT}, {"role": "user", "content": content}],
        temperature=0.0,
        max_tokens=150,
    )
    if not raw:
        return False
    try:
        cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        verdict = json.loads(cleaned)
    except Exception as e:
        print(f"[automod] parse failed: {e} | raw: {raw}", flush=True)
        return False
    if not verdict.get("violate"):
        return False

    category = verdict.get("category", "other")
    reason = f"Automod: {category}"
    punishment = verdict.get("action", "none")
    if AUTOMOD_LADDER.index(punishment) > AUTOMOD_LADDER.index(AUTOMOD_CAP):
        punishment = AUTOMOD_CAP

    if AUTOMOD_LOG_ONLY:
        await log_case(message.guild, message.author, client.user, f"Automod (dry run: {punishment})", reason,
                        new_case(message.author.id, 0, "automod", reason))
        return False

    if punishment != "none":
        try:
            await message.delete()
        except Exception:
            pass

    if punishment == "warn":
        case_id = new_case(message.author.id, 0, "warn", reason)
        try:
            await message.author.send(f"You have been warned in **{message.guild.name}**.\nReason: {reason}")
        except Exception:
            pass
        await log_case(message.guild, message.author, client.user, "Automod Warn", reason, case_id)
    elif punishment == "timeout":
        try:
            await message.author.timeout(timedelta(minutes=AUTOMOD_TIMEOUT), reason=reason)
            case_id = new_case(message.author.id, 0, "timeout", reason)
            await log_case(message.guild, message.author, client.user, f"Automod Timeout ({AUTOMOD_TIMEOUT}m)", reason, case_id)
        except Exception:
            pass
    elif punishment == "kick":
        try:
            await message.author.kick(reason=reason)
            case_id = new_case(message.author.id, 0, "kick", reason)
            await log_case(message.guild, message.author, client.user, "Automod Kick", reason, case_id)
        except Exception:
            pass
    elif punishment == "ban":
        try:
            await message.author.ban(reason=reason)
            case_id = new_case(message.author.id, 0, "ban", reason)
            await log_case(message.guild, message.author, client.user, "Automod Ban", reason, case_id)
        except Exception:
            pass
    elif punishment == "delete":
        case_id = new_case(message.author.id, 0, "delete", reason)
        await log_case(message.guild, message.author, client.user, "Automod Delete", reason, case_id)

    return punishment != "none"


@client.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    if await moderate_message(message):
        return

    content = message.content
    mentioned = client.user in message.mentions
    if mentioned:
        for tag in (f"<@{client.user.id}>", f"<@!{client.user.id}>"):
            content = content.replace(tag, "")
        content = content.strip()

    if not mentioned:
        return

    is_staff = has_tier(message.author, PermTier["MODERATOR"])

    async with message.channel.typing():
        if is_staff and content:
            plan = await parse_action(content)
            if plan:
                lines = []
                for i, step in enumerate(plan, 1):
                    try:
                        result = await execute_action(step, message.guild, message.channel, message.author)
                    except discord.Forbidden:
                        result = "Missing permissions for this step."
                    except Exception as e:
                        result = f"Failed: {e}"
                    lines.append(result if len(plan) == 1 else f"{i}. {result}")
                summary = "\n".join(lines)
                await message.reply(summary[:1900])
                return

        reply = await query_ai(content, message.author.display_name, message.author.id, message)

    if reply:
        await message.reply(reply)
    else:
        await message.reply("AI's not responding right now.", delete_after=5)


@client.event
async def on_ready():
    print(f"[ready] logged in as {client.user} ({client.user.id})", flush=True)


async def cleanup():
    print("[cleanup] starting", flush=True)
    for task in _scheduled_tasks:
        task.cancel()
    await close_http_session()
    print("[cleanup] done", flush=True)


async def main():
    try:
        await client.start(BOT_TOKEN)
    except KeyboardInterrupt:
        pass
    finally:
        await cleanup()
        if not client.is_closed():
            await client.close()


asyncio.run(main())