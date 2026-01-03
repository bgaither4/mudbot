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
    from secrets import PASS
except ImportError:
    print("Error: secrets.py not found. Please create it with PASS variable.")
    sys.exit(1)

USER = "boldr" # Necromancer Character Name
MIN_ENGAGE_HP = 0.70  

class NecroState:
    def __init__(self):
        self.hp, self.max_hp = 100, 100 
        self.position = "standing" 
        self.stand_queued = False
        
        # --- SPELL SYSTEM ---
        self.mem_queue = []  # List of spells to memorize
        self.is_meditating = False
        self.spells_memorized = {"slashing darkness": 0, "chill touch": 0}
        
        # --- SIZE SNIFFER STATE ---
        self.size_cache = {} 
        self.checking_size = None 
        self.size_check_time = 0 # Timeout for size checks
        
        # TIMERS
        self.last_move_time = time.time() 
        self.move_delay = 2.5           
        self.last_room_change = time.time()
        self.room_scan_delay = 1.0      
        self.last_combat_seen = 0 
        self.last_cast_time = 0 
        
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
        
        self.main_bag = "bag" 
        self.combat_balance = True 
        self.room_title = "" # Initialize room title
        self.auto_move = True # Toggle for auto-movement
        
        # Hostiles list
        self.hostiles = {
            # --- LEVEL 1-5 TRASH ---
            "stray hound": "stray", "stray dog": "stray", "rat": "rat",
            "large dog": "dog", "small dog": "dog",
            
            # --- LEVEL 3-8 KOBOLDS ---
            "kobold": "kobold", "kobold worker": "kobold", 
            "kobold child": "kobold",
            
            # --- LEVEL 8-12 BUGBEARS ---
            "bugbear": "bugbear", "large bugbear": "bugbear",
            "bugbear child": "bugbear", "bugbear female": "bugbear",
            
            # --- GENERIC WILDS ---
            "lizard man": "lizard", "lizard": "lizard", "two-headed troll": "troll",
            "troll": "troll", "boar": "boar", "crocodile": "crocodile", 
            "alligator": "alligator", "swamp": "snake", "snake": "snake", 
            "prisoner": "prisoner", "goblin": "goblin", 
            "spider": "spider", "turtle": "turtle", "zombie": "zombie", 
            "skeleton": "skeleton", "ghoul": "ghoul", "dragonfly": "dragonfly",
        }
        
        self.opposites = {'north': 'south', 'south': 'north', 'east': 'west', 'west': 'east', 'up': 'down', 'down': 'up'}

bot = NecroState()

def strip_ansi(text):
    ansi_escape = re.compile(r'\x1B(?:[@-Z\-_]| \[ [0-?]* [ -/]* [@-jklmnoqrywyz] |(?:\d+;\d+)*m)')
    return ansi_escape.sub('', text)

def send_to_game(s, cmd):
    if cmd and cmd.strip(): 
        print(f"{Style.CMD}>>> NECRO ACTION: {cmd}{Style.RESET}")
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

            # Auto-Flee Safety
            if is_fighting and bot.hp < (bot.max_hp * 0.3): # Flee at 30% HP
                send_to_game(bot.sock, "flee")
                time.sleep(0.5)
                continue

            # Size check timeout (5 seconds)
            if bot.checking_size and (current_time - bot.size_check_time) > 5.0:
                print(f"{Style.WARN}>>> SIZE CHECK TIMEOUT: Moving on.{Style.RESET}")
                bot.checking_size = None

            if is_fighting or bot.checking_size:
                continue 

            # --- MEMORIZATION LOGIC ---
            if bot.mem_queue and not is_fighting and not bot.is_meditating:
                if bot.position == "standing":
                    send_to_game(bot.sock, "rest")
                    time.sleep(1.0) 
                    continue
                elif bot.position == "sitting":
                    next_spell = bot.mem_queue[0]
                    send_to_game(bot.sock, f"mem '{next_spell}'")
                    bot.is_meditating = True # Block other actions
                    time.sleep(0.5)
                    send_to_game(bot.sock, "meditate")
                    continue
            
            # While meditating, we still allow prompt parsing (done in listener),
            # but we block movement and targeting.
            if bot.is_meditating:
                # Safety stand-up if needed during meditation (e.g. if we get up but studies not done)
                if bot.position == "standing" and bot.mem_queue:
                    send_to_game(bot.sock, "rest")
                    time.sleep(1.0)
                    send_to_game(bot.sock, "meditate")
                continue

            # --- AUTO MOVEMENT ---
            if bot.auto_move and bot.position == "standing" and not bot.target_to_con and not bot.is_looting:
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
                    else:
                        # No exits known? Look to find them.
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
            # Handles "It's medium in size", "He's medium in size", "She's medium in size"
            size_match = re.search(r"(?:it|he|she)'s\s+(\w+)\s+in size", low_data)
            if size_match and bot.checking_size:
                size_val = size_match.group(1).strip()
                bot.size_cache[bot.checking_size] = size_val
                print(f"{Style.OK}>>> LEARNED: {bot.checking_size} is {size_val} size.{Style.RESET}")
                bot.checking_size = None
                send_to_game(s, f"con {bot.target_to_con}")

            # --- SPELL MEMORIZATION PARSING ---
            if "memorize" in low_data and "spell(s)" in low_data:
                # Check if we are currently busy
                if "currently memorizing" in low_data:
                    bot.is_meditating = True
                    print(f"{Style.OK}>>> ALREADY MEMORIZING. Waiting...{Style.RESET}")
                    
                    # FORCE SIT/MEDITATE if we are slacking off
                    if bot.position == "standing":
                        print(f"{Style.WARN}>>> RESUMING MEDITATION (Sitting down){Style.RESET}")
                        send_to_game(s, "rest")
                        time.sleep(0.5)
                        send_to_game(s, "meditate")
                
                # ALWAYS check for open slots, even if busy
                # Matches: "5 1st and 3 2nd circle spell(s)"
                c1_match = re.search(r"(\d+)\s+1st", low_data)
                c2_match = re.search(r"(\d+)\s+2nd", low_data)
                
                if (c1_match or c2_match) and not bot.mem_queue:
                    c1_count = int(c1_match.group(1)) if c1_match else 0
                    c2_count = int(c2_match.group(1)) if c2_match else 0
                    
                    if c1_count > 0 or c2_count > 0:
                        # Queue 2nd circle spells first, then 1st circle
                        bot.mem_queue = (["chill touch"] * c2_count) + (["slashing darkness"] * c1_count)
                        print(f"{Style.OK}>>> QUEUED: {c2_count}x Chill Touch, {c1_count}x Slashing Darkness{Style.RESET}")

            if "finished memorizing" in low_data:
                print(f"{Style.OK}>>> MEMORIZED SPELL.{Style.RESET}")
                if bot.mem_queue:
                    spell = bot.mem_queue.pop(0)
                    bot.spells_memorized[spell] = bot.spells_memorized.get(spell, 0) + 1
                bot.is_meditating = False 
                
            if "studies are complete" in low_data:
                print(f"{Style.OK}>>> MEDITATION COMPLETE.{Style.RESET}")
                bot.is_meditating = False
                bot.mem_queue = [] # Clear queue just in case
                send_to_game(s, "stand")

            if "start meditating" in low_data:
                bot.is_meditating = True

            if "continue your study" in low_data:
                bot.is_meditating = True
                print(f"{Style.OK}>>> RESUMING STUDY. Meditating...{Style.RESET}")
                send_to_game(s, "meditate")

            # --- ERROR HANDLING ---
            if "not comfortable enough" in low_data or "must sit down" in low_data:
                bot.position = "standing"
                bot.is_meditating = False 
            
            if "already resting" in low_data:
                print(f"{Style.WARN}>>> STATE CORRECTION: Bot thought standing, but is sitting.{Style.RESET}")
                bot.position = "sitting"

            # --- KNOCKDOWN DETECTION ---
            if any(m in low_data for m in ["knocked to the ground", "topple over", "feet first"]):
                bot.position = "sitting"
                if not bot.stand_queued:
                    send_to_game(s, "stand")
                    bot.stand_queued = True

            # --- PROMPT PARSER ---
            # Using low_data and more flexible regex
            # Flexible for <60h/60H 113v/113V Pos: standing>
            # print(f"DEBUG PROMPT PARSE: '{low_data.strip()}'") 
            prompt_match = re.search(r"(\d+)[hH]/(\d+)[hH]\s+(\d+)[vV]/(\d+)[vV]\s+pos:\s+(\w+)", low_data)
            
            if prompt_match:
                bot.hp = int(prompt_match.group(1))
                bot.max_hp = int(prompt_match.group(2))
                bot.position = prompt_match.group(5).strip().lower()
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
                    # CASTING LOGIC
                    if (now - bot.last_cast_time) > 4.0:
                        # Prioritize 2nd Circle: Chill Touch
                        if bot.spells_memorized.get("chill touch", 0) > 0:
                            send_to_game(s, "cast 'chill touch'")
                            bot.spells_memorized["chill touch"] -= 1
                            bot.last_cast_time = now
                        # Fallback to 1st Circle: Slashing Darkness
                        elif bot.spells_memorized.get("slashing darkness", 0) > 0:
                            send_to_game(s, "cast 'slashing darkness'")
                            bot.spells_memorized["slashing darkness"] -= 1
                            bot.last_cast_time = now
                        else:
                            # Out of spells
                            pass

            # --- ROOM PARSING ---
            if "obvious exits:" in low_data or "exits:" in low_data:
                bot.saw_exits = True
                bot.last_room_change = now 
                bot.current_exits = []
                bot.target_to_con = None # Clear stale targets on room change
                bot.checking_size = None
                
                # Capture Room Title (assuming it's the line before the description/exits)
                # This is tricky without a clear delimiter, but usually it's the first line of a block
                lines = low_data.split('\n')
                if lines:
                    possible_title = lines[0].strip()
                    if possible_title and possible_title != bot.room_title:
                        bot.room_title = possible_title
                        # print(f"DEBUG: Room Title set to '{bot.room_title}'")

                # Extract the line containing exits
                try:
                    if "obvious exits:" in low_data:
                        # Split by "obvious exits:" and take the immediate text until newline
                        exit_part = low_data.split("obvious exits:")[1].split('\n')[0]
                    elif "exits:" in low_data:
                        exit_part = low_data.split("exits:")[1].split('\n')[0]
                    else:
                        exit_part = ""
                    
                    # Print what we see for debugging
                    print(f"DEBUG EXIT PART: '{exit_part}'") 
                    
                    # Regex to find directions (ignoring prefix characters for now to fix parsing)
                    matches = re.findall(r"(north|south|east|west|up|down)", exit_part)
                    
                    for direction in matches:
                        # Check for closed doors using regex to allow spaces (e.g. "west #" or "west#")
                        is_closed = bool(re.search(rf"\b{direction}\s*#", exit_part))
                        bot.current_exits.append({"dir": direction, "closed": is_closed})
                    
                    if bot.current_exits:
                        print(f"{Style.OK}>>> EXITS FOUND: {[e['dir'] + ('(closed)' if e['closed'] else '') for e in bot.current_exits]}{Style.RESET}")
                    else:
                         print(f"{Style.WARN}>>> NO EXITS FOUND IN: '{exit_part}'{Style.RESET}")
                        
                except Exception as e:
                    print(f"Exit Parse Error: {e}")

            # --- DEATH & RE-ENTRY ---
            # Look for specific menu options to avoid matching the login banner
            if "[1] Enter the realms" in clean_data or "Choose an option:" in clean_data:
                print(f"{Style.FAIL}>>> YOU DIED (or Menu)! Re-entering game...{Style.RESET}")
                time.sleep(2.0)
                send_to_game(s, "1")
                # Reset State
                bot.target_to_con = None
                bot.mem_queue = []
                bot.is_meditating = False
                bot.auto_move = False 
                print(f"{Style.WARN}>>> AUTO-MOVE DISABLED for safety.{Style.RESET}")
                
                # Queue a mem check for after we load in
                threading.Timer(5.0, lambda: send_to_game(s, "mem")).start()

            # --- TARGETING ---
            scan_buffer = re.sub(r"<.*?>", "", low_data)
            is_healthy = bot.hp >= (bot.max_hp * MIN_ENGAGE_HP)
            
            if bot.saw_exits and is_healthy and not is_fighting and not bot.checking_size:
                for line in scan_buffer.split('\n'):
                    # SKIP LOGIC: Filter out lines that are definitely not mobs
                    clean_line = line.strip()
                    if not clean_line: continue
                    if clean_line == bot.room_title.lower(): continue # Skip room title
                    if "obvious exits:" in clean_line or "exits:" in clean_line: continue
                    if "corpse" in clean_line or "dead" in clean_line: continue
                    
                    # Check against hostile list
                    for keyword, cmd in bot.hostiles.items():
                        # Use regex word boundaries to prevent "rat" matching "decorated"
                        if re.search(r"\b" + re.escape(keyword) + r"\b", clean_line, re.IGNORECASE):
                            if keyword in bot.attempted_mobs:
                                continue
                            
                            # Found a potential mob!
                            bot.target_to_con = cmd
                            bot.attempted_mobs.append(keyword)
                            bot.last_move_time = now + 4.0 
                            
                            if cmd not in bot.size_cache:
                                print(f"{Style.WARN}>>> NEW MOB: Checking size of {cmd}{Style.RESET}")
                                bot.checking_size = cmd
                                bot.size_check_time = now # Start timeout timer
                                send_to_game(s, f"look {cmd}")
                            else:
                                send_to_game(s, f"con {cmd}")
                            break
                    if bot.target_to_con: break

            # --- KILL LOGIC ---
            if bot.target_to_con:
                if any(p in low_data for p in ["perfect match", "simple", "easy", "lucky, punk"]):
                    send_to_game(s, f"kill {bot.target_to_con}")
                    send_to_game(s, f"order all kill {bot.target_to_con}") # PET ATTACK!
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
                # Check mem slots after kill
                send_to_game(s, "mem")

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
        print(f"{Style.OK}>>> NECRO BOT STARTED. Good luck, {USER}!{Style.RESET}")
        print(f"{Style.OK}>>> COMMANDS: /move (Toggle Walking){Style.RESET}")
        
        while True:
            try:
                line = input()
                if not line: continue
                
                if line.strip().lower() == "/move":
                    bot.auto_move = not bot.auto_move
                    status = "ENABLED" if bot.auto_move else "DISABLED"
                    color = Style.OK if bot.auto_move else Style.WARN
                    print(f"{color}>>> AUTO-MOVE: {status}{Style.RESET}")
                else:
                    send_to_game(s, line)
            except EOFError: break
    except Exception as e: print(f"Failed: {e}")

if __name__ == "__main__":
    start_bot()
