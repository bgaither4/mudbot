import socket, threading, re, sys, time, random

class Style:
    CMD = '\033[1;36m'
    WARN = '\033[93m'
    FAIL = '\033[91m'
    OK = '\033[92m'
    RESET = '\033[0m'

# --- CONFIG ---
HOST, PORT = "achaea.com", 23
try:
    from secrets import USER, PASS
except ImportError:
    print("Error: secrets.py not found. Please create it with USER and PASS variables.")
    sys.exit(1)
CURRENT_WEAPON = "sword" 
USE_KICK = True
USE_BASH = True     
MIN_ENGAGE_HP = 0.70  

class TrollState:
    def __init__(self):
        self.hp, self.max_hp = 403, 403 
        self.position = "standing" 
        self.stand_queued = False
        
        # --- SIZE SNIFFER STATE ---
        self.size_cache = {} # Stores {'troll': 'large', 'dragonfly': 'small'}
        self.checking_size = None # Tracks the name of the mob we are looking at
        
        # TIMERS
        self.last_move_time = time.time() 
        self.move_delay = 2.5           
        self.last_room_change = time.time()
        self.room_scan_delay = 1.0      
        self.last_combat_seen = 0 
        
        # NAVIGATION
        self.last_dir = None  
        self.sock = None
        self.target_to_con = None 
        self.current_combat_target = ""
        self.is_looting = False
        self.saw_exits = False  
        self.attempted_mobs = []
        self.current_exits = []
        self.locked_exits = [] 
        
        self.main_bag = "satchel" 
        self.combat_balance = True 
        self.last_kick_time = 0
        self.last_bash_time = 0 

        self.hostiles = {
            "lizard man": "lizard", "lizard": "lizard", "two-headed troll": "troll",
            "troll": "troll", "boar": "boar", "crocodile": "crocodile", 
            "alligator": "alligator", "swamp": "snake", "snake": "snake", 
            "rat": "rat", "prisoner": "prisoner", "goblin": "goblin", 
            "spider": "spider", "turtle": "turtle", "zombie": "zombie", 
            "skeleton": "skeleton", "ghoul": "ghoul", "dragonfly": "dragonfly"
        }
        
        self.opposites = {'north': 'south', 'south': 'north', 'east': 'west', 'west': 'east', 'up': 'down', 'down': 'up'}

bot = TrollState()

def strip_ansi(text):
    ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-jklmnoqrywyz]|(?:\d+;\d+)*m)')
    return ansi_escape.sub('', text)

def send_to_game(s, cmd):
    if cmd and cmd.strip(): 
        print(f"{Style.CMD}>>> TROLL ACTION: {cmd}{Style.RESET}")
        s.sendall(f"{cmd}\n".encode())

def bot_heartbeat():
    while True:
        try:
            if not bot.sock: 
                time.sleep(1)
                continue
            
            time.sleep(0.1) 
            current_time = time.time()
            is_fighting = (current_time - bot.last_combat_seen < 4.0)

            if is_fighting and bot.hp < 150:
                send_to_game(bot.sock, "flee")
                time.sleep(0.5)
                continue

            if is_fighting or bot.checking_size:
                continue 

            if bot.position == "standing" and not bot.target_to_con and not bot.is_looting:
                if (current_time - bot.last_move_time) > bot.move_delay:
                    if (current_time - bot.last_room_change) < bot.room_scan_delay:
                        continue
                    if bot.current_exits:
                        opp = bot.opposites.get(bot.last_dir)
                        valid_choices = [e for e in bot.current_exits if e['dir'] != opp and e['dir'] not in bot.locked_exits]
                        if not valid_choices:
                            valid_choices = [e for e in bot.current_exits if e['dir'] not in bot.locked_exits]
                        if valid_choices:
                            choice = random.choice(valid_choices)
                            if choice.get('closed', False):
                                send_to_game(bot.sock, f"open {choice['dir']}")
                            else:
                                send_to_game(bot.sock, choice['dir'])
                                bot.last_dir = choice['dir']
                            bot.last_move_time = current_time
                            bot.current_exits = [] 
                            bot.saw_exits = False 
                            bot.attempted_mobs = []
                        else:
                            send_to_game(bot.sock, "look")
                            bot.last_move_time = current_time 

        except Exception as e: 
            print(f"Heartbeat Error: {e}")
            break

def game_listener(s):
    while True:
        try:
            raw_bytes = s.recv(4096)
            if not raw_bytes: break
            raw_output = raw_bytes.decode('ascii', errors='ignore')
            print(raw_output, end="")
            sys.stdout.flush()

            clean_data = strip_ansi(raw_output)
            low_data = clean_data.lower()
            now = time.time()

            # --- SIZE SNIFFER PARSER ---
            size_match = re.search(r"it's\s+(\w+)\s+in size", low_data)
            if size_match and bot.checking_size:
                size_val = size_match.group(1).strip()
                bot.size_cache[bot.checking_size] = size_val
                print(f"{Style.OK}>>> LEARNED: {bot.checking_size} is {size_val} size.{Style.RESET}")
                bot.checking_size = None
                # Now that we know size, con it
                send_to_game(s, f"con {bot.target_to_con}")

            # --- KNOCKDOWN DETECTION ---
            if any(m in low_data for m in ["knocked to the ground", "topple over", "feet first"]):
                bot.position = "sitting"
                if not bot.stand_queued:
                    send_to_game(s, "stand")
                    bot.stand_queued = True

            # --- PROMPT PARSER ---
            prompt_match = re.search(r"(\d+)/(\d+)hp\s+(\d+)/(\d+)mv\s+Pos:\s+(\w+)", clean_data)
            combat_prompt_match = re.search(r"(\d+)h/(\d+)H.*TP:\s+(\w+).*E:\s+(\w+)", clean_data)

            if prompt_match or combat_prompt_match:
                if prompt_match:
                    bot.hp = int(prompt_match.group(1))
                    bot.max_hp = int(prompt_match.group(2))
                    bot.position = prompt_match.group(5).strip().lower()
                else:
                    bot.hp = int(combat_prompt_match.group(1))
                    bot.max_hp = int(combat_prompt_match.group(2))
                    pos_code = combat_prompt_match.group(3).strip().lower()
                    bot.current_combat_target = combat_prompt_match.group(4).strip().lower()
                    if pos_code == "sta": bot.position = "standing"
                    else: bot.position = "sitting"
                
                if bot.position == "standing":
                    bot.stand_queued = False

            # --- COMBAT DETECTION ---
            if "ec:" in low_data or "tc:" in low_data or "fighting you" in low_data or "lucky, punk" in low_data:
                bot.last_combat_seen = now

            is_fighting = (now - bot.last_combat_seen < 4.0)

            # --- COMBAT ACTIONS ---
            if is_fighting:
                if bot.position != "standing":
                    if not bot.stand_queued:
                        send_to_game(s, "stand")
                        bot.stand_queued = True
                else:
                    # SIZE-AWARE TACTICS
                    target_size = bot.size_cache.get(bot.current_combat_target, "unknown")
                    can_bash = target_size in ["medium", "large", "huge"] if target_size != "unknown" else True
                    
                    if USE_BASH and can_bash and (now - bot.last_bash_time) > 6.5:
                        send_to_game(s, "bash")
                        bot.last_bash_time = now
                    elif USE_KICK and (now - bot.last_kick_time) > 4.5:
                        send_to_game(s, "kick")
                        bot.last_kick_time = now

            # --- ROOM PARSING ---
            if "obvious exits:" in low_data or "exits: -" in low_data:
                bot.saw_exits = True
                bot.last_room_change = now 
                bot.current_exits = []
                exit_line = low_data.split("exits:")[1].split('\n')[0]
                matches = re.findall(r"-(north|south|east|west|up|down)\s*(#)?", exit_line)
                for direction, door_symbol in matches:
                    bot.current_exits.append({"dir": direction, "closed": door_symbol == "#"})

            # --- TARGETING ---
            scan_buffer = re.sub(r"<.*?>", "", low_data)
            is_healthy = bot.hp >= (bot.max_hp * MIN_ENGAGE_HP)
            
            if bot.saw_exits and is_healthy and not is_fighting and not bot.checking_size:
                for line in scan_buffer.split('\n'):
                    if any(verb in line for verb in ["is here", "standing", "searching", "rapidly"]):
                        for keyword, cmd in bot.hostiles.items():
                            if keyword in line and keyword not in bot.attempted_mobs:
                                if "corpse" not in line and "dead" not in line:
                                    bot.target_to_con = cmd
                                    bot.attempted_mobs.append(keyword)
                                    bot.last_move_time = now + 4.0 
                                    
                                    # SIZE SNIFFER TRIGGERS HERE
                                    if cmd not in bot.size_cache:
                                        print(f"{Style.WARN}>>> NEW MOB: Checking size of {cmd}{Style.RESET}")
                                        bot.checking_size = cmd
                                        send_to_game(s, f"look {cmd}")
                                    else:
                                        send_to_game(s, f"con {cmd}")
                                    break
                        if bot.target_to_con: break

            # --- KILL LOGIC (Added 'punk' handler) ---
            if bot.target_to_con:
                if any(p in low_data for p in ["perfect match", "simple", "easy", "lucky, punk"]):
                    send_to_game(s, f"kill {bot.target_to_con}")
                    bot.target_to_con = None
                elif "chicken" in low_data or "needle" in low_data:
                    bot.target_to_con = None
                    bot.saw_exits = True 

            # --- LOOT ---
            if any(msg in scan_buffer for msg in ["is dead!", "death cry", "you have slain"]):
                bot.last_combat_seen = 0 
                bot.is_looting = True
                time.sleep(0.3) 
                send_to_game(s, "get all corpse") 
                send_to_game(s, f"put all {bot.main_bag}")
                bot.last_move_time = now + 1.5 
                bot.saw_exits = False
                send_to_game(s, "look")
                bot.is_looting = False

        except Exception as e: 
            print(f"Listener Error: {e}")
            break

def start_bot():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    bot.sock = s
    try:
        s.connect((HOST, PORT))
        time.sleep(2)
        s.sendall(f"{USER}\n{PASS}\n".encode())
        time.sleep(2)
        send_to_game(s, "color on")
        send_to_game(s, "prompt <%h/%Hhp %v/%Vmv Pos: %p>")
        send_to_game(s, "look")
        threading.Thread(target=game_listener, args=(s,), daemon=True).start()
        threading.Thread(target=bot_heartbeat, daemon=True).start()
        while True:
            try:
                line = input()
                if line: send_to_game(s, line)
            except EOFError: break
    except Exception as e: print(f"Failed: {e}")

if __name__ == "__main__":
    start_bot()