import telebot
import os
import pdfplumber
import re
from datetime import datetime, timedelta
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from flask import Flask
import threading

# ================== TOKEN ==================
BOTTOKEN = "7972205321:AAFeS4k8zRc7X69r1Pqu1mhxo1kJgcYk9CI"

bot = telebot.TeleBot(BOTTOKEN)

# ================== FLASK (RENDER FIX) ==================
app = Flask(__name__)

@app.route('/')
def home():
    return "Bot is running"

def run_web():
    app.run(host='0.0.0.0', port=10000, debug=False, use_reloader=False)

threading.Thread(target=run_web).start()

# ================== STORAGE ==================
FOLDER = "driverlogs"
if not os.path.exists(FOLDER):
    os.makedirs(FOLDER)

user_data = {}

# ================== START ==================
@bot.message_handler(commands=['start'])
def send_welcome(message):
    bot.reply_to(message, "🚛 ELD Parser Active. Send PDF.")

# ================== HELPERS ==================

def extract_driver(text):
    match = re.search(r"Driver Name\s+([A-Za-z]+\s+[A-Za-z]+)", text)
    return match.group(1) if match else "Unknown"

def clean_location(loc):
    loc = re.sub(r"\d+(\.\d+)?", "", loc)
    loc = re.sub(r"\s+", " ", loc)

    match = re.search(r"of\s+(.+?,\s*[A-Z]{2})", loc)
    if match:
        return match.group(1)

    return loc.strip()

def format_time(dt):
    return dt.strftime("%m/%d %I:%M %p")

# ================== PARSER ==================

def parse_logs(text):
    pattern = r"(\d{2}/\d{2}, \d{2}:\d{2}:\d{2}).*?(Off Duty|Sleeper|Driving|On Duty).*?(.+)"
    matches = re.findall(pattern, text)

    logs = []

    for time_str, status, location in matches:
        try:
            dt = datetime.strptime(time_str, "%m/%d, %H:%M:%S")
            logs.append({
                "time": dt,
                "status": status,
                "location": location.strip()
            })
        except:
            continue

    logs.sort(key=lambda x: x["time"])
    return logs

def find_blocks(logs):
    blocks = []
    current = None

    for log in logs:
        if log["status"] in ["Off Duty", "Sleeper"]:
            if current is None:
                current = {
                    "start": log["time"],
                    "location": log["location"]
                }
        else:
            if current:
                current["end"] = log["time"]
                current["duration"] = current["end"] - current["start"]
                blocks.append(current)
                current = None

    return blocks

def get_latest_shift(blocks):
    valid = [b for b in blocks if b["duration"] >= timedelta(hours=10)]
    return max(valid, key=lambda x: x["end"]) if valid else None

def get_latest_cycle(blocks):
    valid = [b for b in blocks if b["duration"] >= timedelta(hours=34)]
    return max(valid, key=lambda x: x["end"]) if valid else None

# ================== PICKUP ==================
def get_pickup_info(logs):
    current_start = None
    last_break_index = None

    for i in range(len(logs)):
        log = logs[i]

        if log["status"] in ["Off Duty", "Sleeper"]:
            if current_start is None:
                current_start = log["time"]
        else:
            if current_start:
                duration = log["time"] - current_start

                if duration >= timedelta(hours=10):
                    last_break_index = i

                current_start = None

    if last_break_index is not None:
        for j in range(last_break_index, len(logs)):
            if logs[j]["status"] == "Driving":
                return logs[j]
        return logs[last_break_index]

    return None

# ================== HANDLE PDF ==================
@bot.message_handler(content_types=['document'])
def handle_docs(message):
    try:
        if message.document.mime_type != 'application/pdf':
            bot.reply_to(message, "❌ Send PDF only")
            return

        bot.reply_to(message, "⏳ Processing...")

        file_info = bot.get_file(message.document.file_id)
        downloaded_file = bot.download_file(file_info.file_path)

        filename = message.document.file_name or "log.pdf"
        path = os.path.join(FOLDER, filename)

        with open(path, 'wb') as f:
            f.write(downloaded_file)

        # --- Extract text ---
        text = ""
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    text += t + "\n"

        # --- Parse ---
        logs = parse_logs(text)
        blocks = find_blocks(logs)

        shift = get_latest_shift(blocks)
        cycle = get_latest_cycle(blocks)
        pickup = get_pickup_info(logs)
        driver = extract_driver(text)

        user_data[message.chat.id] = {
            "driver": driver,
            "cycle": cycle,
            "shift": shift,
            "pickup": pickup
        }

        # --- Buttons ---
        markup = InlineKeyboardMarkup(row_width=3)
        markup.add(
            InlineKeyboardButton("📦 Pickup", callback_data="pickup"),
            InlineKeyboardButton("🔁 Cycle", callback_data="cycle"),
            InlineKeyboardButton("🛌 Shift", callback_data="shift")
        )

        bot.send_message(message.chat.id, f"Driver: {driver}\n\nChoose:", reply_markup=markup)

    except Exception as e:
        bot.reply_to(message, f"Error: {str(e)}")

# ================== BUTTON HANDLER ==================
@bot.callback_query_handler(func=lambda call: True)
def handle_buttons(call):
    bot.answer_callback_query(call.id)

    data = user_data.get(call.message.chat.id)

    if not data:
        bot.send_message(call.message.chat.id, "Send PDF first.")
        return

    driver = data["driver"]

    if call.data == "pickup":
        pickup = data["pickup"]

        if pickup:
            msg = f"""Driver: {driver}

Pickup Info:
Time: {format_time(pickup['time'])}
Day: {pickup['time'].strftime('%A')}
Location: {clean_location(pickup['location'])}
"""
        else:
            msg = "Pickup Info: Not Found"

        bot.send_message(call.message.chat.id, msg)

    elif call.data == "cycle":
        cycle = data["cycle"]

        if cycle:
            msg = f"""Driver: {driver}

Cycle Info:
From: {format_time(cycle['start'])}
Till: {format_time(cycle['end'])}
Location: {clean_location(cycle['location'])}
"""
        else:
            msg = "No 34h Cycle Found"

        bot.send_message(call.message.chat.id, msg)

    elif call.data == "shift":
        shift = data["shift"]

        if shift:
            msg = f"""Driver: {driver}

Shift Info:
From: {format_time(shift['start'])}
Till: {format_time(shift['end'])}
Location: {clean_location(shift['location'])}
"""
        else:
            msg = "No 10h Shift Found"

        bot.send_message(call.message.chat.id, msg)

# ================== RUN ==================
print("🚀 Bot Running...")
bot.infinity_polling(skip_pending=True)