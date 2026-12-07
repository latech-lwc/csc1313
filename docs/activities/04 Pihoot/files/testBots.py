###########################################################################################
# Name: Pi-hoot test bots (instructor)
# Description: Pretends to be a classroom of clickers so the server can be tested
#              without any Raspberry Pis. Each bot joins with a fake 8-digit student ID
#              (90000001, 90000002, ...) and a name (Bot 1, Bot 2, ...), waits a random time after
#              each QUESTION, and sends a random ANSWER.
#
# Usage:       python3 test_bots.py [--host 127.0.0.1] [--port 5000] [--count 10]
#              (start quiz_server.py first)
###########################################################################################
import argparse
import random
import socket
import threading
import time


def bot(student_id, name, host, port, max_delay):
    sock = socket.create_connection((host, port))
    sock.sendall(f"JOIN {student_id} {name}\n".encode())
    buffer = ""
    while True:
        data = sock.recv(1024)
        if not data:
            print(f"{name}: server closed the connection")
            return
        buffer += data.decode()
        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "QUESTION":
                # answer after a random delay, without blocking the reader
                letter = random.choice("ABCD")
                delay = random.uniform(1, max_delay)
                threading.Timer(delay, sock.sendall, args=[f"ANSWER {letter}\n".encode()]).start()
            elif parts[0] in ("RESULT", "GAMEOVER", "ERROR"):
                print(f"{name}: {line}")


def main():
    parser = argparse.ArgumentParser(description="Pi-hoot test bots")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--max-delay", type=float, default=15,
                        help="longest a bot waits before answering (seconds)")
    args = parser.parse_args()

    for i in range(1, args.count + 1):
        threading.Thread(target=bot, args=(str(90000000 + i), f"Bot {i}", args.host, args.port, args.max_delay),
                         daemon=True).start()
        time.sleep(0.1)
    print(f"{args.count} bots running; press Ctrl+C to stop")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
