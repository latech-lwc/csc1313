import RPi.GPIO as GPIO
from time import sleep
import socket

IP = "192.168.86.24"
PORT = 5000
ID = "10233906"
NAME = "Zak"

choices = [17, 18, 27, 22]
answers = ["A", "B", "C", "D"]
correctLED = 26
wrongLED = 12
buffer = "" # holds text received from server that does not make a complete message

def setupGPIO():
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(choices, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    GPIO.setup(correctLED, GPIO.OUT)
    GPIO.setup(wrongLED, GPIO.OUT)

def showResult(result):
    GPIO.output(correctLED, result == "CORRECT")
    GPIO.output(wrongLED, result == "WRONG" or result == "NONE")

def connect():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect((IP, PORT))
    sock.settimeout(0.05)
    return sock

def sendMessage(sock, message):
    print(f"sending: {message}")
    sock.sendall((message + "\n").encode())

def receiveMessages(sock):
    global buffer
    try:
        data = sock.recv(1024)
    except socket.timeout:
        return []
    if data == b"":
        raise ConnectionError("the server closed the connection")
    buffer += data.decode()
    lines = buffer.split("\n")
    buffer = lines.pop()
    return lines

if __name__ == "__main__":
    setupGPIO()
    showResult("")
    sock = connect()
    print(f"connected to {IP}:{PORT}")
    sendMessage(sock, "JOIN " + ID + " " + NAME)
    canAnswer = False

    try:
        while True:
            for message in receiveMessages(sock):
                print(f"received: {message}")
                parts = message.split()
                if (len(parts) == 0):
                        continue

                if parts[0] == "QUESTION":
                    canAnswer = True
                    showResult("")

                elif parts[0] == "RESULT":
                    canAnswer = False
                    showResult(parts[1])
                    print(f"score: {parts[2]}")

                elif parts[0] == "GAMEOVER":
                    print(f"final rank: {parts[1]} score: {parts[2]}")

            for choice in choices:
                if (GPIO.input(choice) == GPIO.HIGH):
                    i = choices.index(choice)
                    print(f"selection: {choice} -> {answers[i]}")
                    if canAnswer:
                        sendMessage(sock, "ANSWER " + answers[i])
                        canAnswer = False
                    sleep(1) # delay the input from being spam detected

    except KeyboardInterrupt:
        print("BYE")
    except ConnectionError as error:
        print(f"connection lost: {error}")
    finally:
        GPIO.cleanup()
        sock.close()
