import socket, threading, re, sys, time, random

class Style:
    CMD = '\033[1;36m'  # Cyan
    WARN = '\033[93m'   # Yellow
    FAIL = '\033[91m'   # Red
    OK = '\033[92m'     # Green
    RESET = '\033[0m'

# --- CONFIG ---
HOST, PORT = "mud.durismud.com", 7777 
try:
    from secrets import USER, PASS
except ImportError:
    print("Error: secrets.py not found. Please create it with USER and PASS variables.")
    sys.exit(1)

# --- ZONES ---
ZONES = {
    "MIBA": {
        "min_level": 1,
        "max_level": 14,
        "hostiles": ["hunter", "guard", "warrior", "pygmy", "spider"],
        "landmark": None,
        # Exact phrases from 'SURVEY'
        "survey_match": ["land of Miba", "Aureliana Forests", "Lake Vundamere"]
    },
    "MINIA": {
        "min_level": 15,
        "max_level": 25,
        "hostiles": ["pixie", "sprite", "guard", "spider", "hare"],
        "landmark": "minia",
        # Exact phrase you just confirmed
        "survey_match": ["land of Minia", "Pixie Village"]
    }
}

class BotState:
    def __init__(self):
        self.hp = 750
        self.level = 10
        self.balance = True
        
        # ZONE STATE
        self.current_zone_name = "Wilderness" 
        self.is_traveling = False
        self.travel_target = None
        self.last_zone_check = 0 
        
        # STATUS
        self.is_asleep = False
        self.is_bound = False
        self.is_prone = False
        self.has_shrine = False 
        self.shrine_checked = False
        
        # TIMERS
        self.last_action_time = time.time()
        self.last_writhe_time = 0 
        self.last_score_check = time.time()
        self.writhe_delay = 5.0
        self.action_delay = 3.5
        self.room_scan_delay = 1.2 
        self.last_room_change = time.time()
        
        # WORLD & COMBAT
        self.room_title = ""
        self.exits = []
        self.last_dir = None
        self.target = None
        self.auto_loot = False
        
        self.hostiles = []
        self.forbidden = ["corpse", "dead", "flies", "butterfly", "girl", "Beku", "chieftain", "Rimba", "Jelli", "priest"]
        
        self.sh = {"north":"n","south":"s","east":"e","west":"w","northeast":"ne","northwest":"nw","southeast":"se","southwest":"sw","up":"u","down":"d","in":"in","out":"out"}
        self.opps = {'n':'s','s':'n','e':'w','w':'e','ne':'sw','sw':'ne','nw':'se','se':'nw','u':'d','d':'u','in':'out','out':'in'}

bot = BotState()

def send(s, cmd):
    if cmd:
        print(f"{Style.CMD}>>> ACTION: {cmd}{Style.RESET}")
        s.sendall(f"{cmd}\n".encode())

# --- LOGIC: ZONE MIGRATION ---
def check_zone_migration(s):
    if bot.is_traveling: return 

    for zone_name, data in ZONES.items():
        if data["min_level"] <= bot.level <= data["max_level"]:
            
            # If we are NOT in the correct zone (e.g. Wilderness or wrong village)
            if bot.current_zone_name != zone_name:
                print(f"{Style.WARN}>>> LEVEL {bot.level}: MIGRATING TO {zone_name}...{Style.RESET}")
                
                bot.hostiles = data["hostiles"]
                
                target = data["landmark"]
                if target:
                    print(f"{Style.WARN}>>> AUTO-PILOT ENGAGED: Driving to {target}{Style.RESET}")
                    bot.travel_target = target
                    bot.is_traveling = True
                else:
                    bot.current_zone_name = zone_name
                    bot.is_traveling = False
            break

# --- THREAD 1: LISTENER ---
def game_listener(s):
    global bot
    while True:
        try:
            raw = s.recv(4096).decode('ascii', errors='ignore')
            if not raw: break
            print(raw, end=""); sys.stdout.flush()
            
            clean = re.sub(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-jklmnoqrywyz]|(?:\d+;\d+)*m)', '', raw)
            low = clean.lower()

            # 1. PARSE PROMPT
            if "h," in low:
                hp_match = re.search(r"(\d+)h,", low)
                if hp_match: bot.hp = int(hp_match.group(1))
                bot.balance = "ex" in low

            # 2. PARSE LEVEL
            lvl_match = re.search(r"Level\s*:\s*(\d+)", clean, re.IGNORECASE)
            if lvl_match:
                bot.level = int(lvl_match.group(1))
                check_zone_migration(s)

            # 3. TRAVEL ARRIVAL
            if "reached your destination" in low or "arrive at" in low:
                if bot.is_traveling:
                    print(f"{Style.OK}>>> ARRIVED! Checking Zone...{Style.RESET}")
                    bot.is_traveling = False
                    bot.travel_target = None
                    send(s, "survey") 

            # 4. SURVEY DETECTION (The key fix)
            if "discern that you are in" in low:
                
                # Check for Specific Zones (Minia, Miba)
                found_zone = False
                for z_name, z_data in ZONES.items():
                    if any(m.lower() in low for m in z_data["survey_match"]):
                        if bot.current_zone_name != z_name:
                            print(f"{Style.OK}>>> ZONE UPDATE: Confirmed {z_name}.{Style.RESET}")
                            bot.current_zone_name = z_name
                            bot.hostiles = z_data["hostiles"]
                            bot.is_traveling = False
                            bot.travel_target = None
                        found_zone = True
                        break
                
                # Check for Wilderness (Lost/Traveling)
                if not found_zone and "wilderness" in low:
                    if bot.current_zone_name != "Wilderness":
                        print(f"{Style.WARN}>>> ZONE CHECK: We are in Wilderness (Transit).{Style.RESET}")
                        bot.current_zone_name = "Wilderness"
                    # Trigger migration check to force travel if we aren't moving
                    check_zone_migration(s)

            # 5. ROOM DETECTION
            if ". (road)" in clean or "(indoors)" in clean:
                line = clean.split('\n')[0].strip()
                if line and line != bot.room_title:
                    bot.room_title = line
                    if not bot.target:
                        bot.target = None
                    bot.exits = []
                    bot.last_room_change = time.time()
                    bot.has_shrine = False; bot.shrine_checked = False

            if "shrine" in low or "altar" in low: bot.has_shrine = True

            # 6. EXIT PARSER
            for line in low.split('\n'):
                if "you see" in line and "leading" in line:
                    found = re.findall(r"\b(" + "|".join(bot.sh.keys()) + r")\b", line)
                    if found: bot.exits = [bot.sh[d] for d in found]

            # 7. SCANNER
            if bot.balance and not bot.target and not bot.is_bound and not bot.is_traveling:
                sentences = re.split(r'[.\n]+', low)
                for sentence in sentences:
                    if any(f in sentence for f in bot.forbidden): continue
                    found = next((h for h in bot.hostiles if h in sentence), None)
                    if found:
                        valid_verbs = ["is here", "stands", "stalks", "trots", "are here", "there are", "lounging"]
                        is_here = re.search(r'\bhere\b', sentence)
                        if any(v in sentence for v in valid_verbs) or is_here:
                            bot.target = found; send(s, f"con {found}"); break

            # 8. EVENTS
            if "you have slain" in low:
                bot.target = None; bot.auto_loot = True; bot.balance = False
                send(s, "settarget none")

        except Exception as e: print(f"Listener Error: {e}"); break

# --- THREAD 2: HEARTBEAT ---
def bot_heartbeat(s):
    global bot
    while True:
        try:
            time.sleep(0.1)
            now = time.time()

            if (now - bot.last_score_check) > 60:
                send(s, "score") 
                bot.last_score_check = now

            if (now - bot.last_zone_check) > 60:
                send(s, "survey")
                bot.last_zone_check = now

            if bot.is_bound:
                if (now - bot.last_writhe_time) > bot.writhe_delay:
                    send(s, "writhe"); bot.last_writhe_time = now; bot.last_action_time = now
                continue

            if bot.is_prone:
                if bot.balance and (now - bot.last_action_time) > 1.0:
                    send(s, "stand"); bot.last_action_time = now
                continue

            # LOOT
            if bot.auto_loot:
                if not bot.balance: continue 
                send(s, "drop corpse")
                send(s, "get gold") 
                if bot.has_shrine: send(s, "offer corpse")
                bot.auto_loot = False
                continue

            # TRAVEL EXECUTION
            if bot.is_traveling and not bot.target:
                if bot.travel_target and bot.balance:
                    print(f"{Style.CMD}>>> TRAVEL: Executing queued walk to {bot.travel_target}{Style.RESET}")
                    send(s, f"walk to {bot.travel_target}")
                    bot.travel_target = None 
                continue 

            if bot.hp < 600 and bot.balance:
                if (now - bot.last_action_time) > 1.0: send(s, "sip health"); bot.last_action_time = now
                continue

            if bot.target and bot.balance:
                send(s, f"kill {bot.target}"); bot.last_action_time = now
                continue

            if bot.balance and not bot.target and (now - bot.last_action_time) > bot.action_delay:
                if (now - bot.last_room_change) < bot.room_scan_delay: continue
                
                if bot.has_shrine and not bot.shrine_checked:
                    send(s, "offer corpse"); bot.shrine_checked = True; bot.last_action_time = now; continue 

                if bot.exits:
                    move = None
                    if "Entrance to Miba" in bot.room_title: move = "nw"
                    elif "Beku's hut" in bot.room_title: move = "s"
                    elif "Archway to Minia" in bot.room_title: move = "ne" 
                    else:
                        opp = bot.opps.get(bot.last_dir)
                        valid = [e for e in bot.exits if e != opp]
                        move = random.choice(valid if valid else bot.exits)
                    if move in bot.exits:
                        send(s, move); bot.last_dir = move; bot.last_action_time = now; bot.exits = []
                    else: send(s, "l"); bot.last_action_time = now
                else: send(s, "l"); bot.last_action_time = now

        except Exception as e: print(f"Heartbeat Error: {e}"); break

def start():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.connect((HOST, PORT))
        time.sleep(1); s.sendall(f"{USER}\n{PASS}\n".encode()); time.sleep(2)
        send(s, "config pagelength 100")
        send(s, "config autopickup off")
        send(s, "map") 
        send(s, "l")
        
        t1 = threading.Thread(target=game_listener, args=(s,), daemon=True)
        t1.start()
        t2 = threading.Thread(target=bot_heartbeat, args=(s,), daemon=True)
        t2.start()
        
        while True:
            l = input()
            if l: send(s, l)
    except Exception as e: print(f"Connection Failed: {e}")

if __name__ == "__main__":
    start()