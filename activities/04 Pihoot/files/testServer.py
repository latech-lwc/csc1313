###########################################################################################
# Name: Pihoot test server
# Description: A tiny stand-in for the instructor's quiz server, for testing your clicker
#              by yourself. Run it in one terminal and your client in another (set
#              IP = "127.0.0.1" and PORT = 5000 in your client).
#
#              - Everything your client sends is printed here.
#              - A JOIN is answered with WELCOME, and an ANSWER with GOT.
#              - Anything you type here (then ENTER) is sent to your client, so you can
#                play the instructor, e.g.:  QUESTION 1     or     RESULT CORRECT 850
#
# Usage:       python3 testServer.py [port]
###########################################################################################
import socket
import sys
import threading

port = int(sys.argv[1]) if len(sys.argv) > 1 else 5000

server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("0.0.0.0", port))
server.listen(1)
print(f"test server listening on port {port}, waiting for your client...")

conn, addr = server.accept()
print(f"client connected from {addr[0]}")
print("type a message and press ENTER to send it to your client (Ctrl+C to quit)\n")


def reply(text):
    print(f"  sending: {text}")
    conn.sendall((text + "\n").encode())


def listen():
    buffer = ""
    while True:
        try:
            data = conn.recv(1024)
        except OSError:
            break
        if data == b"":
            print("client disconnected")
            break
        buffer += data.decode()
        lines = buffer.split("\n")
        buffer = lines.pop()
        for line in lines:
            print(f"received: {line!r}")
            parts = line.split()
            if len(parts) >= 3 and parts[0] == "JOIN":
                reply("WELCOME " + " ".join(parts[2:]))
            elif len(parts) == 2 and parts[0] == "ANSWER":
                reply("GOT " + parts[1])
            else:
                print("  (that does not look like a JOIN or ANSWER message)")


threading.Thread(target=listen, daemon=True).start()
try:
    while True:
        reply(input())
except (KeyboardInterrupt, EOFError):
    print("bye")
finally:
    conn.close()
    server.close()
