###########################################################################################
# Name:
# Date:
# Description: A networked quiz clicker. Four push-button switches answer A, B, C, and D.
# The answer is sent to the quiz server over TCP, and a green or red LED
# shows whether it was correct.
###########################################################################################
import RPi.GPIO as GPIO
from time import sleep
import socket

# the quiz server's address and port, your student ID, and your name (your instructor will
# give you the address and port; they are also shown on the projector)
IP = "" # the server's IP address
PORT = 0000 # the server's port
ID = "" # your 8-digit student ID 
NAME = "" # your name, as it should appear on the scoreboard

choices = [17, 18, 27, 22] # the switch pins for A, B, C, D
answers = ["A", "B", "C", "D"] # the answer for each switch, in the same order
correctLED = 26
wrongLED = 12

# holds text received from the server that does not yet make a complete message
buffer = ""

def setupGPIO():
    pass

# lights the green or red LED for a result ("CORRECT", "WRONG", 
# or "NONE") any other value (such as "") turns both off
def showResult(result):
    pass

# connects to the quiz server and returns the connected socket
def connect():
    # create a TCP socket called sock and connect it to the 
    # server (IP and PORT) wait at most 0.05 seconds for each 
    # recv() so that we can keep checking the switches
    pass

# sends one message (a line of text) to the server
def sendMessage(sock, message):
    # send the message to the server (remember the "\n" at the end, 
    # and that sockets send bytes)
    pass

# returns a list of the complete messages received from the server
# (the list is empty if nothing arrived in the last 0.05 seconds)
def receiveMessages(sock):
    global buffer
    pass


if __name__ == "__main__":
    setupGPIO()
    showResult("")

    # connect to the server and join the quiz
    sock = connect()
    print(f"connected to {IP}:{PORT}")
    # join the quiz by sending the JOIN message with your student ID 
    # and your name (see the protocol: JOIN <student id> <name>)

    canAnswer = False   # True while a question is open and we have not yet answered

    try:
        while True:
            # 1. handle every message the server sent

            # react to the server's messages (you get back QUESTION and RESULT)

            # QUESTION: a question is open; allow an answer and clear the result LEDs
            # RESULT: the question closed; stop allowing answers and 
            # light the green or red LED (parts[1] is the result)

            # 2. check each switch; a press sends that answer
            
            # if an answer is allowed, send the ANSWER message
            # for this switch (answers[i]), then stop allowing answers

            sleep(1) # delay the input from being spam detected

    except KeyboardInterrupt:
        print("bye")
    except ConnectionError as error:
        print(f"connection lost: {error}")
    finally:
        # reset the GPIO pins and close the connection
        GPIO.cleanup()
        sock.close()
