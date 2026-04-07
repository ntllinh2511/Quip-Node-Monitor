import logging
import json
import os
import re
import subprocess
import platform
from datetime import datetime, timezone
from telegram import Update
from telegram.ext import ApplicationBuilder, ContextTypes, CommandHandler

TOKEN = "YOUR_TELEGRAM_BOT_TOKEN_HERE"
LOG_FILE = "data/logs/quip-node.log"
DB_FILE = "quip_db.json"
SIGNATURE = "\n\nBUILT WITH ❤️ BY ntllinh2511"
HEARTBEAT_TIMEOUT_SECONDS = 900
PURGE_TIMEOUT_SECONDS = 86400

logging.basicConfig(format='%(asctime)s - %(levelname)s - %(message)s', level=logging.INFO)

def get_utc_now_str():
    return datetime.now(timezone.utc).strftime("%H:%M:%S UTC")

def get_utc_timestamp():
    return datetime.now(timezone.utc).timestamp()

def escape_md(text):
    return str(text).replace('_', '\\_').replace('*', '\\*').replace('`', '\\`').replace('[', '\\[')

def load_db():
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, 'r') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_db(data):
    with open(DB_FILE, 'w') as f:
        json.dump(data, f, indent=4)

def eval_status(last_seen_ts):
    try:
        ts = float(last_seen_ts)
        time_diff = get_utc_timestamp() - ts
        return "🟢 ACTIVE" if time_diff <= HEARTBEAT_TIMEOUT_SECONDS else "🔴 LOST"
    except Exception:
        return "🔴 LOST"

def detect_host_hardware():
    cpus = os.cpu_count() or 1
    gpus = 0
    os_name = platform.system().lower()
    hw_type = "[⭐ OWNER-CPU]"

    if os_name in ["linux", "windows"]:
        try:
            kwargs = {}
            if os.name == 'nt':
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                kwargs['startupinfo'] = startupinfo
                
            result = subprocess.run(['nvidia-smi', '--query-gpu=name', '--format=csv,noheader'], capture_output=True, text=True, **kwargs)
            if result.returncode == 0 and result.stdout.strip():
                gpus = len([line for line in result.stdout.strip().split('\n') if line])
                hw_type = "[⭐ OWNER-GPU]"
        except Exception:
            pass
            
    elif os_name == "darwin":
        try:
            result = subprocess.run(['system_profiler', 'SPDisplaysDataType'], capture_output=True, text=True)
            if 'Metal' in result.stdout or 'Apple' in result.stdout:
                gpus = 1
                hw_type = "[⭐ OWNER-GPU]"
        except Exception:
            pass

    return cpus, gpus, hw_type

def parse_logs():
    db = load_db()
    if not os.path.exists(LOG_FILE):
        return db

    ip_pattern = re.compile(r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d+)")
    owner_pattern = re.compile(r"\[([^\]]+)\s+-\s+0x[a-fA-F0-9]+\]")
    time_pattern = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})")
    name_pattern = re.compile(r'"node_name"\s*:\s*"([^"]+)"')
    cpu_pattern = re.compile(r'"num_cpus"\s*:\s*(\d+)')

    try:
        current_log_time = os.path.getmtime(LOG_FILE)
    except Exception:
        current_log_time = get_utc_timestamp()

    host_cpus, host_gpus, host_hw_type = detect_host_hardware()
    owner_name_global = "Unknown_Owner"

    with open(LOG_FILE, 'r', encoding='utf-8', errors='ignore') as f:
        for line in f:
            t_match = time_pattern.search(line)
            if t_match:
                try:
                    dt = datetime.strptime(t_match.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
                    current_log_time = dt.timestamp()
                except Exception:
                    pass

            o_match = owner_pattern.search(line)
            if o_match: 
                owner_name_global = o_match.group(1).strip()
                if "my_node" not in db:
                    db["my_node"] = {
                        "name": f"{owner_name_global} (OWNER)",
                        "cpus": host_cpus,
                        "gpu_count": host_gpus,
                        "type": host_hw_type,
                        "last_seen_ts": current_log_time,
                        "ip": "Localhost"
                    }
                else:
                    db["my_node"]["last_seen_ts"] = current_log_time
                    db["my_node"]["name"] = f"{owner_name_global} (OWNER)"
                    db["my_node"]["cpus"] = host_cpus
                    db["my_node"]["gpu_count"] = host_gpus
                    db["my_node"]["type"] = host_hw_type

            addr_m = ip_pattern.search(line)
            if addr_m:
                addr = addr_m.group(1)
                
                if addr not in db:
                    db[addr] = {"name": addr, "cpus": 0, "gpu_count": 0, "type": "[🐧 LINUX-CPU]", "last_seen_ts": 0, "ip": addr}

                if '{"' in line and '}' in line:
                    n_match = name_pattern.search(line)
                    if n_match:
                        db[addr]["name"] = n_match.group(1)
                    
                    c_match = cpu_pattern.search(line)
                    if c_match:
                        db[addr]["cpus"] = int(c_match.group(1))

                    line_low = line.lower()
                    is_mac = '"metal"' in line_low or '/users/' in line_low or 'mac' in line_low
                    is_win = 'c:\\' in line_low or 'c:/' in line_low or 'desktop-' in line_low or 'win-' in line_low or 'windows' in line_low
                    
                    hw_pattern = re.compile(r'"(cuda|gpu|metal|rocm)"\s*:')
                    
                    if hw_pattern.search(line_low):
                        if is_mac:
                            db[addr]["type"] = "[🍎 MAC-GPU]"
                        elif is_win:
                            db[addr]["type"] = "[🪟 WIN-GPU]"
                        else:
                            db[addr]["type"] = "[🐧 LINUX-GPU]"
                        
                        cuda_idx = line_low.find('"cuda": {')
                        if cuda_idx != -1:
                            sub_line = line_low[cuda_idx:]
                            gpus = len(re.findall(r'"\d+"\s*:\s*\{', sub_line))
                            db[addr]["gpu_count"] = gpus if gpus > 0 else 1
                        else:
                            db[addr]["gpu_count"] = 1
                    else:
                        if is_mac:
                            db[addr]["type"] = "[🍏 MAC-CPU]"
                        elif is_win:
                            db[addr]["type"] = "[🪟 WIN-CPU]"
                        else:
                            db[addr]["type"] = "[🐧 LINUX-CPU]"
                        db[addr]["gpu_count"] = 0

                if "active" in line.lower() or "established" in line.lower():
                    db[addr]["last_seen_ts"] = current_log_time

    current_ts = get_utc_timestamp()
    stale_keys = [k for k, v in db.items() if k != "my_node" and (current_ts - float(v.get('last_seen_ts', 0))) > PURGE_TIMEOUT_SECONDS]
                
    for k in stale_keys:
        del db[k]

    return db

async def send_paginated_list(update: Update, nodes, title):
    if not nodes:
        await update.message.reply_text(f"{title}\n━━━━━━━━━━━━━━\n⚠️ No records found.{SIGNATURE}", parse_mode='Markdown')
        return

    msg = f"{title}\n━━━━━━━━━━━━━━\n"
    for i, n in enumerate(nodes[:50], 1):
        name = escape_md(n.get('name') or 'N/A')[:14]
        hw = n.get('type') or "[🐧 LINUX-CPU]"
        cpus = n.get('cpus', 0)
        gpus = n.get('gpu_count', 0)
        
        if "-GPU]" in hw:
            unit = "GPUs" if gpus > 1 else "GPU "
            res_str = f"{gpus}{unit}+{cpus}C " if cpus > 0 else f" {gpus} {unit}  "
        else:
            res_str = f"   {cpus:>3}C   "

        msg += f"{i:02}. `{res_str}` | {hw} | {name}\n"

        if i == 25 and len(nodes) > 25:
            msg += "*(Continued...)*"
            await update.message.reply_text(msg, parse_mode='Markdown')
            msg = f"{title} (Part 2)\n━━━━━━━━━━━━━━\n"

    if msg:
        await update.message.reply_text(msg + SIGNATURE, parse_mode='Markdown')

async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db = parse_logs()
    save_db(db)
    
    active_nodes = [v for k, v in db.items() if k != "my_node" and eval_status(v.get("last_seen_ts")) == "🟢 ACTIVE"]
    lost_nodes = [v for k, v in db.items() if k != "my_node" and eval_status(v.get("last_seen_ts")) == "🔴 LOST"]
    
    active_count = len(active_nodes)
    lost_count = len(lost_nodes)
    total_tracked = active_count + lost_count
    
    gpu_nodes = sum(1 for v in active_nodes if "-GPU]" in v.get('type', ''))
    cpu_nodes = active_count - gpu_nodes
    mac_nodes = sum(1 for v in active_nodes if "MAC" in v.get('type', ''))
    win_nodes = sum(1 for v in active_nodes if "WIN" in v.get('type', ''))
    
    health_pct = (active_count / total_tracked * 100) if total_tracked > 0 else 0
    bar = "🟩" * int(health_pct / 10) + "⬜" * (10 - int(health_pct / 10))
    
    msg = (
        f"📊 *Quip Network Health Report*\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🟢 REAL-TIME Active: `{active_count}`\n"
        f"🔴 Offline (<24h): `{lost_count}`\n"
        f"🚀 Active GPU Nodes: `{gpu_nodes}`\n"
        f"🖥️ Active CPU Nodes: `{cpu_nodes}`\n"
        f"🍎 Apple Mac: `{mac_nodes}` | 🪟 Windows: `{win_nodes}`\n\n"
        f"📈 *Network Pulse: {health_pct:.1f}%*\n{bar}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🕒 Updated: `{get_utc_now_str()}`{SIGNATURE}"
    )
    await update.message.reply_text(msg, parse_mode='Markdown')

async def top_gpu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db = parse_logs()
    save_db(db)
    gpu_nodes = [v for v in db.values() if "GPU]" in v.get('type', '') and eval_status(v.get('last_seen_ts')) == "🟢 ACTIVE"]
    sorted_gpus = sorted(gpu_nodes, key=lambda x: (x.get('gpu_count', 0), x.get('cpus', 0)), reverse=True)
    await send_paginated_list(update, sorted_gpus, "🚀 *Top 50 Active GPU Miners*")

async def top_cpu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db = parse_logs()
    save_db(db)
    cpu_nodes = [v for v in db.values() if "CPU]" in v.get('type', '') and eval_status(v.get('last_seen_ts')) == "🟢 ACTIVE"]
    sorted_cpus = sorted(cpu_nodes, key=lambda x: x.get('cpus', 0), reverse=True)
    await send_paginated_list(update, sorted_cpus, "🖥️ *Top 50 Active CPU Miners*")

async def active_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db = parse_logs()
    save_db(db)
    active_nodes = [v for v in db.values() if eval_status(v.get('last_seen_ts')) == "🟢 ACTIVE"]
    sorted_active = sorted(active_nodes, key=lambda x: (x.get('gpu_count', 0), x.get('cpus', 0)), reverse=True)
    await send_paginated_list(update, sorted_active, "🟢 *All Active Miners (Mixed)*")

async def check(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: `/check <query>`")
        return
    query = " ".join(context.args).lower()
    db = parse_logs()
    save_db(db)
    
    found = [v for v in db.values() if query in str(v.get('name','')).lower() or query in str(v.get('ip','')).lower()]

    if not found:
        await update.message.reply_text(f"❌ Node '{query}' not found.")
        return

    for res in found[:3]:
        hw = res.get('type') or "[🐧 LINUX-CPU]"
        cpus = res.get('cpus', 0)
        gpus = res.get('gpu_count', 0)
        ts = res.get('last_seen_ts', 0)
        
        if "-GPU]" in hw:
            unit = "GPUs" if gpus > 1 else "GPU"
            res_str = f"{gpus} {unit} + {cpus} Cores" if cpus > 0 else f"{gpus} {unit}"
        else:
            res_str = f"{cpus} Cores"
            
        try:
            ls = datetime.fromtimestamp(float(ts), timezone.utc).strftime("%H:%M:%S UTC") if ts else "N/A"
        except Exception:
            ls = "N/A"
            
        rt_status = eval_status(ts)

        msg = (
            f"🔎 *Node Detail: {escape_md(res.get('name', 'Unknown'))}*\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📍 Status: {rt_status}\n"
            f"⚡ Resource: `{res_str}` | {hw}\n"
            f"🌐 Address: `{res.get('ip', 'Unknown')}`\n"
            f"🕒 Last Active: `{ls}`\n"
            f"━━━━━━━━━━━━━━━━━━{SIGNATURE}"
        )
        await update.message.reply_text(msg, parse_mode='Markdown')

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = (
        "🌐 *Quip Pulse - Global Monitor Bot*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "📊 `/stats` - Real-time Network Health\n"
        "🚀 `/topgpu` - Top 50 GPU Miners\n"
        "🖥️ `/topcpu` - Top 50 CPU Miners\n"
        "🟢 `/active` - All Online Miners\n"
        "🔎 `/check <name>` - Deep search\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🕒 UTC Standard Tracking.{SIGNATURE}"
    )
    await update.message.reply_text(msg, parse_mode='Markdown')

if __name__ == '__main__':
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler(['start', 'help'], help_cmd))
    app.add_handler(CommandHandler('stats', stats))
    app.add_handler(CommandHandler('topgpu', top_gpu))
    app.add_handler(CommandHandler('topcpu', top_cpu))
    app.add_handler(CommandHandler('active', active_list))
    app.add_handler(CommandHandler('check', check))
    logging.info(f"Quip Global Monitor Bot initialized at {get_utc_now_str()}")
    app.run_polling()
