###########################################################################################
# Name: Pihoot quiz server (instructor)
# Description: Runs on the instructor's computer and drives the projector.
#              Students' RPi clickers connect over TCP, join with their 8-digit student
#              ID and their name, and submit answers (A-D). The server keeps score,
#              tells each clicker whether its answer was correct, and saves every answer
#              to a CSV file. The projector shows names only; IDs never appear on screen.
#
# Usage:       python3 quiz_server.py [--port 5000] [--questions questions.txt] [--time 30]
#                                     [--results results.csv] [--roster roster.csv]
#
#              --roster (optional): a CSV with student ID in the first column and name in
#              the second (a header row is fine). Only IDs on the roster can join, and the
#              results file shows the roster name beside the name each student typed.
#
# Controls:    ENTER or SPACE  advance (start quiz -> close question -> next question)
#              F11             toggle full screen
#              ESC             leave full screen
#
# Protocol:    every message is one line of text ending in "\n"
#   client -> server:   JOIN <student id> <name>  (8 digits, then a name; must be first)
#                       ANSWER <letter>           (A, B, C, or D)
#   server -> client:   WELCOME <name>            (join accepted)
#                       QUESTION <number>         (a question is open; choose an answer)
#                       GOT <letter>              (your answer was recorded)
#                       RESULT CORRECT <score>    (after the question closes)
#                       RESULT WRONG <score>
#                       RESULT NONE <score>       (you did not answer in time)
#                       GAMEOVER <rank> <score>   (the quiz is finished)
#                       ERROR <explanation>       (something you sent was not understood)
#
# Requires only the Python standard library (tkinter is included with most installs;
# on Debian/Ubuntu/Raspberry Pi OS: sudo apt install python3-tk).
###########################################################################################
import argparse
import csv
import os
import socket
import threading
import time
import tkinter as tk

LETTERS = ["A", "B", "C", "D"]
ID_LENGTH = 8          # digits in a student ID
MAX_NAME_LENGTH = 20   # longer names are cut short
EXAMPLE_JOIN = f"JOIN {'12345678901234'[:ID_LENGTH]} Ada Lovelace"
COLORS = {"A": "#e21b3c", "B": "#1368ce", "C": "#d89e00", "D": "#26890c"}
DIM = "#4a4a55"
BG = "#1e1e2e"
FG = "#ffffff"
MUTED = "#a6adc8"


###########################################################################################
# Questions
###########################################################################################
def load_questions(path):
    """Read questions from a simple text file.

    Each question is a block of lines like:
        Q: What is 1 + 1 in binary?
        A: 10
        B: 11
        C: 01
        D: 2
        ANSWER: A
    Two- and three-choice questions are fine (just leave out C and/or D).
    Blank lines and lines starting with # are ignored.
    """
    questions = []
    current = None

    def finish(q, line_no):
        if not q["choices"]:
            raise ValueError(f"question ending near line {line_no} has no choices")
        letters = sorted(q["choices"])
        if letters != LETTERS[:len(letters)]:
            raise ValueError(f"question '{q['text']}' must use choices starting at A with no gaps")
        if q.get("answer") not in q["choices"]:
            raise ValueError(f"question '{q['text']}' needs an ANSWER line naming one of its choices")
        questions.append(q)

    with open(path, encoding="utf-8") as f:
        line_no = 0
        for line_no, raw in enumerate(f, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, value = line.partition(":")
            key, value = key.strip().upper(), value.strip()
            if not sep:
                raise ValueError(f"line {line_no}: expected 'KEY: value', got '{line}'")
            if key == "Q":
                if current is not None:
                    finish(current, line_no)
                current = {"text": value, "choices": {}, "answer": None}
            elif current is None:
                raise ValueError(f"line {line_no}: a question must start with 'Q:'")
            elif key in LETTERS:
                current["choices"][key] = value
            elif key == "ANSWER":
                current["answer"] = value.upper()
            else:
                raise ValueError(f"line {line_no}: unknown key '{key}'")
        if current is not None:
            finish(current, line_no)

    if not questions:
        raise ValueError("no questions found")
    return questions


###########################################################################################
# Game state (shared between the network threads and the display; always use the lock)
###########################################################################################
def is_student_id(text):
    """A student ID is exactly ID_LENGTH digits (0-9)."""
    return len(text) == ID_LENGTH and all(c in "0123456789" for c in text)


def clean_name(text):
    """Keep only printable characters, squeeze spaces, and cut to MAX_NAME_LENGTH."""
    text = "".join(c for c in text if c.isprintable())
    return " ".join(text.split())[:MAX_NAME_LENGTH].strip()


def load_roster(path):
    """Read a class roster: student ID in the first column, name in the second.
    Rows whose first column is not a student ID (such as a header) are skipped."""
    roster = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            if row and is_student_id(row[0].strip()):
                roster[row[0].strip()] = row[1].strip() if len(row) > 1 else ""
    if not roster:
        raise ValueError(f"no {ID_LENGTH}-digit student IDs found in {path}")
    return roster


class Connection:
    """One student's TCP connection."""

    def __init__(self, sock, address):
        self.sock = sock
        self.address = f"{address[0]}:{address[1]}"
        self.student = None
        self.send_lock = threading.Lock()

    def who(self):
        return self.student.id if self.student else "?"

    def send(self, message):
        print(f"  -> {self.address} ({self.who()}): {message}")
        with self.send_lock:
            try:
                self.sock.sendall((message + "\n").encode("utf-8"))
            except OSError:
                pass  # the reader thread will notice the broken connection


class Student:
    def __init__(self, student_id, name):
        self.id = student_id
        self.name = name         # what the projector shows
        self.score = 0
        self.connection = None   # None while disconnected; the score is kept if they rejoin
        self.answer = None       # answer to the current question
        self.answer_time = None  # seconds after the question opened
        self.answers = {}        # question number -> letter, for the results file


class QuizGame:
    LOBBY, OPEN, REVEAL, FINAL = "LOBBY", "OPEN", "REVEAL", "FINAL"

    def __init__(self, questions, question_time, results_path, roster=None):
        self.lock = threading.Lock()
        self.questions = questions
        self.question_time = question_time
        self.results_path = results_path
        self.roster = roster     # student ID -> name, or None to accept any ID
        self.index = -1
        self.state = QuizGame.LOBBY
        self.students = {}       # student ID -> Student
        self.opened_at = None
        self.counts = {}         # letter -> number of answers (filled at reveal)
        self.log = []            # recent events, shown in the lobby for debugging

    # ----- helpers (call with the lock held) -----
    def _log(self, console_text, screen_text=None):
        print(console_text)
        self.log.append(time.strftime("%H:%M:%S ") + (screen_text or console_text))
        del self.log[:-8]

    def _question(self):
        return self.questions[self.index]

    def _ranking(self):
        return sorted(self.students.values(), key=lambda s: (-s.score, s.name.lower(), s.id))

    # ----- called from network threads -----
    def handle_message(self, conn, text):
        """Process one line from a client. Replies are sent after the lock is released."""
        print(f"<-  {conn.address} ({conn.who()}): {text}")
        parts = text.split(maxsplit=1)
        command = parts[0].upper()
        argument = parts[1].strip() if len(parts) > 1 else ""

        with self.lock:
            if command == "JOIN":
                replies = self._join(conn, argument)
            elif command == "ANSWER":
                replies = self._answer(conn, argument)
            else:
                replies = [f"ERROR unknown command '{parts[0][:20]}' (expected JOIN or ANSWER)"]
            for r in replies:
                if r.startswith("ERROR"):
                    # the lobby log is projected, so it never shows what a student typed
                    self._log(f"{conn.address}: sent '{text[:40]}' -> {r}",
                              f"{conn.address}: {r}")

        for r in replies:
            conn.send(r)

    def _join(self, conn, argument):
        if conn.student is not None:
            return ["ERROR you have already joined"]
        # the argument is the student ID, a space, and then the name (which may contain spaces)
        parts = argument.split(maxsplit=1)
        student_id = parts[0] if parts else ""
        name = clean_name(parts[1]) if len(parts) > 1 else ""
        if not is_student_id(student_id):
            return [f"ERROR JOIN needs your {ID_LENGTH}-digit student ID and then your name, e.g. {EXAMPLE_JOIN}"]
        if not name:
            return [f"ERROR JOIN needs your name after your student ID, e.g. {EXAMPLE_JOIN}"]
        if self.roster is not None and student_id not in self.roster:
            return ["ERROR that student ID is not on the class roster"]
        student = self.students.get(student_id)
        if student is not None and student.connection is not None:
            return ["ERROR that student ID is already connected"]
        if student is None:
            student = Student(student_id, name)
            self.students[student_id] = student
            verb = "joined"
        else:
            student.name = name   # a rejoin may fix a typo in the name
            verb = "rejoined"
        # the console (your screen only) shows the ID; the projected log shows only the name
        self._log(f"{student_id} ({name}) {verb} from {conn.address}",
                  f"{name} {verb} from {conn.address}")
        student.connection = conn
        conn.student = student
        replies = [f"WELCOME {student.name}"]
        if self.state == QuizGame.OPEN and student.answer is None:
            replies.append(f"QUESTION {self.index + 1}")  # late joiners can still answer
        return replies

    def _answer(self, conn, letter):
        letter = letter.upper()
        student = conn.student
        if student is None:
            return ["ERROR send JOIN <student id> before answering"]
        if self.state != QuizGame.OPEN:
            return ["ERROR no question is open right now"]
        if letter not in self._question()["choices"]:
            valid = ", ".join(sorted(self._question()["choices"]))
            return [f"ERROR '{letter[:10]}' is not a choice for this question (choose {valid})"]
        if student.answer is not None:
            return [f"ERROR you already answered {student.answer}"]
        student.answer = letter
        student.answer_time = time.monotonic() - self.opened_at
        student.answers[self.index + 1] = letter
        return [f"GOT {letter}"]

    def disconnect(self, conn):
        with self.lock:
            student = conn.student
            if student is not None and student.connection is conn:
                student.connection = None
                self._log(f"{student.id} ({student.name}) disconnected", f"{student.name} disconnected")

    # ----- called from the display -----
    def advance(self):
        """ENTER was pressed: move to the next stage."""
        with self.lock:
            if self.state == QuizGame.OPEN:
                messages = self._close_question()
            elif self.state in (QuizGame.LOBBY, QuizGame.REVEAL):
                if self.index + 1 < len(self.questions):
                    messages = self._open_next_question()
                else:
                    messages = self._finish()
            else:
                messages = []
        for conn, message in messages:
            conn.send(message)

    def tick(self):
        """Called a few times a second: closes the question when time is up or everyone answered."""
        with self.lock:
            if self.state != QuizGame.OPEN:
                return
            connected = [s for s in self.students.values() if s.connection is not None]
            all_answered = connected and all(s.answer is not None for s in connected)
            out_of_time = self.question_time > 0 and self.time_left() <= 0
            if not (all_answered or out_of_time):
                return
            messages = self._close_question()
        for conn, message in messages:
            conn.send(message)

    def time_left(self):
        return max(0.0, self.question_time - (time.monotonic() - self.opened_at))

    def _open_next_question(self):
        self.index += 1
        self.state = QuizGame.OPEN
        self.opened_at = time.monotonic()
        for student in self.students.values():
            student.answer = None
            student.answer_time = None
        self._log(f"question {self.index + 1} opened")
        return [(s.connection, f"QUESTION {self.index + 1}")
                for s in self.students.values() if s.connection is not None]

    def _close_question(self):
        self.state = QuizGame.REVEAL
        correct = self._question()["answer"]
        self.counts = {letter: 0 for letter in self._question()["choices"]}
        messages = []
        for student in self.students.values():
            if student.answer is None:
                result = "NONE"
            else:
                self.counts[student.answer] += 1
                result = "CORRECT" if student.answer == correct else "WRONG"
            if result == "CORRECT":
                student.score += self._points(student.answer_time)
            if student.connection is not None:
                messages.append((student.connection, f"RESULT {result} {student.score}"))
        self._log(f"question {self.index + 1} closed")
        self._save_results()
        return messages

    def _points(self, seconds):
        """Kahoot-style: 1000 points for an instant answer, down to 500 at the buzzer."""
        if self.question_time <= 0:
            return 1000
        fraction_left = max(0.0, 1 - seconds / self.question_time)
        return round(500 + 500 * fraction_left)

    def _finish(self):
        self.state = QuizGame.FINAL
        messages = []
        for rank, student in enumerate(self._ranking(), 1):
            if student.connection is not None:
                messages.append((student.connection, f"GAMEOVER {rank} {student.score}"))
        self._log("quiz finished")
        return messages

    def _save_results(self):
        """Write every student's answers so far to a CSV file (rewritten after each question)."""
        asked = self.index + 1
        header = ["student_id", "name"] + (["roster_name"] if self.roster is not None else [])
        for n in range(1, asked + 1):
            header.append(f"Q{n} [{self.questions[n - 1]['answer']}]")
        header += ["correct", "answered", "score"]
        rows = []
        for student in sorted(self.students.values(), key=lambda s: s.id):
            answers = [student.answers.get(n, "") for n in range(1, asked + 1)]
            correct = sum(1 for n in range(1, asked + 1)
                          if student.answers.get(n) == self.questions[n - 1]["answer"])
            who = [student.id, student.name]
            if self.roster is not None:
                who.append(self.roster.get(student.id, ""))
            rows.append(who + answers + [correct, len(student.answers), student.score])
        temp_path = self.results_path + ".tmp"
        try:
            with open(temp_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(header)
                writer.writerows(rows)
            os.replace(temp_path, self.results_path)
        except OSError as error:
            self._log(f"could not save results: {error}")

    def snapshot(self):
        """A copy of everything the display needs, taken under the lock."""
        with self.lock:
            snap = {
                "state": self.state,
                "index": self.index,
                "total": len(self.questions),
                "students": [(s.name, s.score, s.connection is not None,
                              s.answer is not None) for s in self._ranking()],
                "counts": dict(self.counts),
                "log": list(self.log),
            }
            if self.state in (QuizGame.OPEN, QuizGame.REVEAL):
                snap["question"] = self._question()
                snap["time_left"] = self.time_left() if self.state == QuizGame.OPEN else 0
            return snap


###########################################################################################
# Networking: one thread accepts connections, one thread per student reads lines
###########################################################################################
def accept_loop(server_sock, game):
    while True:
        sock, address = server_sock.accept()
        threading.Thread(target=client_loop, args=(sock, address, game), daemon=True).start()


def client_loop(sock, address, game):
    conn = Connection(sock, address)
    print(f"connection from {conn.address}")
    buffer = b""
    try:
        while True:
            data = sock.recv(1024)
            if not data:          # the client closed the connection
                break
            buffer += data
            # a message is complete once we have seen its "\n"
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                text = line.decode("utf-8", errors="replace").strip()
                if text:
                    game.handle_message(conn, text)
            if len(buffer) > 1024:  # a very long line with no "\n": the client forgot the newline
                conn.send("ERROR message too long (did you forget the \\n at the end?)")
                buffer = b""
    except OSError:
        pass
    finally:
        game.disconnect(conn)
        sock.close()


def local_ip():
    """The address students should connect to (the one this computer uses on the LAN)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))  # no packet is sent; this just picks a route
        return probe.getsockname()[0]
    except OSError:
        return socket.gethostbyname(socket.gethostname())
    finally:
        probe.close()


###########################################################################################
# Projector display
###########################################################################################
class Display:
    def __init__(self, game, address_text):
        self.game = game
        self.address_text = address_text
        self.root = tk.Tk()
        self.root.title("Pihoot")
        self.root.geometry("1280x720")
        self.root.configure(bg=BG)
        self.canvas = tk.Canvas(self.root, bg=BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.root.bind("<Return>", lambda e: self.game.advance())
        self.root.bind("<space>", lambda e: self.game.advance())
        self.root.bind("<F11>", lambda e: self.root.attributes(
            "-fullscreen", not self.root.attributes("-fullscreen")))
        self.root.bind("<Escape>", lambda e: self.root.attributes("-fullscreen", False))
        self.refresh()

    def run(self):
        self.root.mainloop()

    def refresh(self):
        self.game.tick()
        self.draw(self.game.snapshot())
        self.root.after(200, self.refresh)

    # ----- drawing helpers -----
    def font(self, scale, bold=False):
        size = max(10, int(self.canvas.winfo_height() * scale))
        return ("Helvetica", size, "bold" if bold else "normal")

    def text(self, x, y, s, scale, color=FG, bold=False, anchor="center", width=None):
        self.canvas.create_text(x, y, text=s, fill=color, font=self.font(scale, bold),
                                anchor=anchor, width=width)

    def draw(self, snap):
        self.canvas.delete("all")
        w = max(self.canvas.winfo_width(), 200)
        h = max(self.canvas.winfo_height(), 200)
        {"LOBBY": self.draw_lobby, "OPEN": self.draw_question,
         "REVEAL": self.draw_question, "FINAL": self.draw_final}[snap["state"]](snap, w, h)

    def draw_lobby(self, snap, w, h):
        self.text(w / 2, h * 0.10, "Pihoot!", 0.09, bold=True)
        self.text(w / 2, h * 0.21, self.address_text, 0.05, color=COLORS["C"], bold=True)
        students = snap["students"]
        self.text(w / 2, h * 0.30, f"{len(students)} student(s) joined", 0.035, color=MUTED)
        # names in a grid (4 across, 8 down); grey = disconnected
        cols, shown = 4, 32
        for i, (name, _, connected, _) in enumerate(students[:shown]):
            x = w * (0.14 + 0.24 * (i % cols))
            y = h * (0.37 + 0.048 * (i // cols))
            self.text(x, y, name, 0.028, color=FG if connected else DIM, bold=True)
        if len(students) > shown:
            self.text(w / 2, h * 0.37 + h * 0.048 * 8, f"+ {len(students) - shown} more",
                      0.025, color=MUTED)
        # recent events help when debugging student connections
        for i, line in enumerate(snap["log"][-6:]):
            self.text(w * 0.03, h * (0.78 + 0.028 * i), line, 0.022, color=MUTED, anchor="w")
        self.text(w * 0.97, h * 0.95, "Press ENTER to start", 0.025, color=MUTED, anchor="e")

    def draw_question(self, snap, w, h):
        q = snap["question"]
        revealing = snap["state"] == "REVEAL"
        self.text(w * 0.03, h * 0.05, f"Question {snap['index'] + 1} of {snap['total']}",
                  0.03, color=MUTED, anchor="w")
        if not revealing and self.game.question_time > 0:
            r = h * 0.06
            cx, cy = w * 0.93, h * 0.08
            self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill=COLORS["B"], outline="")
            self.text(cx, cy, str(int(snap["time_left"] + 0.99)), 0.05, bold=True)
        self.text(w / 2, h * 0.22, q["text"], 0.055, bold=True, width=w * 0.8)

        # the answer boxes, in a 2 x 2 grid
        box_w, box_h = w * 0.45, h * 0.17
        for i, letter in enumerate(sorted(q["choices"])):
            x0 = w * 0.04 + (i % 2) * (box_w + w * 0.02)
            y0 = h * 0.40 + (i // 2) * (box_h + h * 0.025)
            is_correct = letter == q["answer"]
            color = COLORS[letter] if (not revealing or is_correct) else DIM
            self.canvas.create_rectangle(x0, y0, x0 + box_w, y0 + box_h, fill=color, outline="")
            label = f"{letter}   {q['choices'][letter]}"
            self.text(x0 + w * 0.02, y0 + box_h / 2, label, 0.04, bold=True,
                      anchor="w", width=box_w * 0.75)
            if revealing:
                mark = "\u2714 " if is_correct else ""
                self.text(x0 + box_w - w * 0.02, y0 + box_h / 2,
                          f"{mark}{snap['counts'].get(letter, 0)}", 0.05, bold=True, anchor="e")

        students = snap["students"]
        if revealing:
            leaders = "     ".join(f"{i}. {name}  {score}" for i, (name, score, _, _)
                                   in enumerate(students[:5], 1))
            self.text(w / 2, h * 0.87, leaders or "No students yet", 0.028, color=FG,
                      width=w * 0.94)
            self.text(w * 0.97, h * 0.95, "Press ENTER for the next question", 0.022,
                      color=MUTED, anchor="e")
        else:
            connected = [s for s in students if s[2]]
            answered = sum(1 for s in connected if s[3])
            self.text(w / 2, h * 0.88, f"{answered} of {len(connected)} students answered",
                      0.035, color=MUTED)
            self.text(w * 0.97, h * 0.95, "Press ENTER to close", 0.022, color=MUTED, anchor="e")

    def draw_final(self, snap, w, h):
        self.text(w / 2, h * 0.10, "Final scores", 0.08, bold=True)
        medal_colors = [COLORS["C"], "#c0c0c0", "#cd7f32"]
        for i, (name, score, _, _) in enumerate(snap["students"][:8]):
            y = h * (0.25 + 0.085 * i)
            color = medal_colors[i] if i < 3 else FG
            self.text(w * 0.22, y, f"{i + 1}.", 0.05, color=color, bold=True, anchor="e")
            self.text(w * 0.25, y, name, 0.05, color=color, bold=True, anchor="w")
            self.text(w * 0.80, y, str(score), 0.05, color=color, bold=True, anchor="e")


###########################################################################################
# Main
###########################################################################################
def main():
    parser = argparse.ArgumentParser(description="Pihoot quiz server")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--questions", default="questions.txt")
    parser.add_argument("--time", type=int, default=30,
                        help="seconds per question (0 = no limit; close with ENTER)")
    parser.add_argument("--results", default=time.strftime("results-%Y%m%d-%H%M.csv"),
                        help="CSV file for every student's answers (saved after each question)")
    parser.add_argument("--roster", default=None,
                        help="optional CSV of student ID, name; only these IDs may join")
    args = parser.parse_args()

    questions = load_questions(args.questions)
    roster = load_roster(args.roster) if args.roster else None
    game = QuizGame(questions, args.time, args.results, roster)

    server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_sock.bind(("0.0.0.0", args.port))   # listen on every network interface
    server_sock.listen()
    address_text = f"Server: {local_ip()}    Port: {args.port}"
    print(f"Loaded {len(questions)} questions. {address_text}")
    print(f"Results will be saved to {os.path.abspath(args.results)}")
    if roster is not None:
        print(f"Roster: {len(roster)} students from {args.roster} (other IDs will be refused)")
    threading.Thread(target=accept_loop, args=(server_sock, game), daemon=True).start()

    Display(game, address_text).run()


if __name__ == "__main__":
    main()
