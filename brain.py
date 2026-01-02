import sys
import json

def process_command(arg):
    # This is a dummy logic function. 
    # Later, this is where you'll check HP, mana, etc.
    
    # Example: If the input text contains "hello", we respond.
    if "hello" in arg.lower():
        # #showme prints to your local screen (visible only to you)
        print("#showme {<030>PYTHON BRAIN: I heard you say hello!}")
        # #send sends a command to the game server
        print("#send {say Hello back to you!}")
    else:
        print(f"#showme {{<030>PYTHON BRAIN: I received input: {arg}}}")

if __name__ == "__main__":
    # sys.argv[1] will be the text sent from TinTin++
    if len(sys.argv) > 1:
        input_text = sys.argv[1]
        process_command(input_text)
    else:
        print("#showme {Python Error: No input received.}")