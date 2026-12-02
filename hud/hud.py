import json
import os
import socket
import sys
import time

import pygame
from dotenv import load_dotenv

load_dotenv()  # read the repo's .env; values already set (e.g. by docker env_file) win

pygame.init()
window = pygame.display.set_mode((1024, 600), pygame.FULLSCREEN)
pygame.display.set_caption("Packet Pong")

clock = pygame.time.Clock()
FIELD_W = 2048

### Put code you want to run once before the game starts below this!
player = os.environ.get("PLAYER", "A").upper()
if player == "A":
    bind_ip = "0.0.0.0"  # engine runs on this same Pi
    bind_port = 9101
    view_offset = FIELD_W / 2  # HMI Pi A is the right-hand screen
elif player == "B":
    bind_ip = "0.0.0.0"
    bind_port = 9102
    view_offset = 0
else:
    print("Invalid PLAYER. Use 'A' or 'B'.")
    sys.exit(1)

udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # IPv4 + UDP
udp_sock.bind((bind_ip, bind_port))  # note: one tuple argument
udp_sock.setblocking(False)

latest_state = None
last_seq = -1
last_state_time = None

font = pygame.font.Font(None, 36)

# TCP control connection to the engine (lobby / pause / rematch)
ENGINE_IP = os.environ.get("ENGINE_IP", "192.168.5.52")
RECONNECT_S = 2
tcp_sock = None
tcp_buf = b""
last_connect_try = 0
ready = {"A": False, "B": False}
board = []

# The one on-screen button sends the command that fits the current phase
COMMANDS = {
    "lobby": "ready",
    "serve": "pause",
    "playing": "pause",
    "paused": "resume",
    "over": "rematch",
}
button = pygame.Rect(340, 10, 120, 40)
button.centerx = window.get_width() / 2

# Network panel: small box in this player's outer top corner, refreshed once per second.
# Inset 40 px from the edge so it never covers this player's paddle (x = 15-25 from the edge).
small_font = pygame.font.Font(None, 22)
panel = pygame.Rect(0, 8, 170, 70)
if player == "A":
    panel.right = window.get_width() - 40  # A is the right-hand screen
else:
    panel.left = 40  # B is the left-hand screen
panel_bg = pygame.Surface(panel.size, pygame.SRCALPHA)
panel_bg.fill((40, 40, 40, 170))  # semi-transparent, so the ball shows through
UDP_TIMEOUT_S = 2  # no state for this long = engine link down
window_start = time.monotonic()  # start of the current 1-second measuring window
window_received = 0  # state packets accepted in this window
window_lost = 0  # seq numbers skipped in this window (lost packets)
pkts_per_s = 0.0
loss_pct = None  # None until there is something to measure


def connect():
    """Opens the TCP connection to the engine and sends hello."""
    global tcp_sock, tcp_buf
    try:
        s = socket.create_connection((ENGINE_IP, 8000), timeout=0.5)
        s.sendall((json.dumps({"t": "hello", "p": player, "v": 1}) + "\n").encode())
        s.setblocking(False)
        tcp_sock, tcp_buf = s, b""
        print("[+] Connected to engine")
    except OSError:
        tcp_sock = None


def send(msg):
    """Sends one command line to the engine."""
    global tcp_sock
    if tcp_sock is None:
        return
    try:
        tcp_sock.sendall((json.dumps(msg) + "\n").encode())
    except OSError:
        tcp_sock.close()
        tcp_sock = None


def screen_x(x):
    """Field x to this screen's x (mirrored, so Player A is on the right)."""
    return FIELD_W - x - view_offset


def draw_status(x, y, ok, label):
    """Draws a green (ok) or red (down) dot followed by a label."""
    pygame.draw.circle(window, (0, 200, 0) if ok else (220, 40, 40), (x + 5, y + 7), 5)
    window.blit(small_font.render(label, True, "white"), (x + 15, y))


def draw_panel():
    """Draws the network panel: packet rate, loss, and link status."""
    udp_ok = (
        last_state_time is not None
        and time.monotonic() - last_state_time < UDP_TIMEOUT_S
    )
    ctrl = latest_state.get("ctrl", {}) if (udp_ok and latest_state) else {}

    window.blit(panel_bg, panel)
    loss = "--" if loss_pct is None else f"{loss_pct:.1f}%"
    rate = small_font.render(f"{pkts_per_s:.0f} pkt/s   {loss} loss", True, "white")
    window.blit(rate, (panel.x + 10, panel.y + 6))
    draw_status(panel.x + 10, panel.y + 28, udp_ok, "UDP")  # engine state stream
    draw_status(panel.x + 90, panel.y + 28, tcp_sock is not None, "TCP")  # control link
    draw_status(panel.x + 10, panel.y + 48, ctrl.get("A", False), "Ctrl A")
    draw_status(panel.x + 90, panel.y + 48, ctrl.get("B", False), "Ctrl B")


### Put code you want to run once before the game starts above this!

should_run = True
while should_run:
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            should_run = False
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                should_run = False

        # Tap the button (or press Space) to send this phase's command
        pressed = (
            event.type == pygame.MOUSEBUTTONDOWN and button.collidepoint(event.pos)
        ) or (event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE)
        if pressed and latest_state is not None:
            command = COMMANDS.get(latest_state["phase"])
            if command:
                send({"t": command})

    ### Put code you want to run every frame below this!
    if tcp_sock is None and time.monotonic() - last_connect_try >= RECONNECT_S:
        last_connect_try = time.monotonic()
        connect()

    if tcp_sock is not None:
        try:
            data = tcp_sock.recv(4096)
        except BlockingIOError:
            data = None  # nothing new this frame
        except OSError:
            data = b""

        if data == b"":
            print("[ERROR] Engine closed the connection")
            tcp_sock.close()
            tcp_sock = None  # retry in RECONNECT_S
        elif data:
            tcp_buf += data
            while b"\n" in tcp_buf:
                line, tcp_buf = tcp_buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("t") == "lobby":
                    ready = msg["ready"]
                elif msg.get("t") == "board":
                    board = msg["rows"]
                elif msg.get("t") == "error":
                    print("[ERROR]", msg.get("msg"))

    while True:
        try:
            data, addr = udp_sock.recvfrom(2048)  # buffer size is 2048 bytes
        except BlockingIOError:
            break  # no more data to read

        try:
            msg = json.loads(data)
        except ValueError:
            continue  # garbled packet, skip it

        if not isinstance(msg, dict) or msg.get("t") != "state":
            continue  # not a state message

        seq = msg.get("seq", -1)
        if seq <= last_seq and last_seq - seq <= 1000:
            continue  # old or duplicate packet (a drop > 1000 means the engine restarted)

        if last_seq >= 0 and seq > last_seq:
            window_lost += seq - last_seq - 1  # skipped seq numbers never arrived
        window_received += 1

        latest_state = msg
        last_seq = seq
        last_state_time = time.monotonic()

    # Once per second, turn the window's counts into the panel's rate and loss
    elapsed = time.monotonic() - window_start
    if elapsed >= 1:
        pkts_per_s = window_received / elapsed
        expected = window_received + window_lost
        loss_pct = 100 * window_lost / expected if expected else None
        window_start = time.monotonic()
        window_received = 0
        window_lost = 0

    # Logic goes above, draw goes below
    window.fill("black")
    draw_panel()  # first, so the ball and paddles draw on top of it

    if latest_state is None:
        text = font.render("Waiting for engine...", True, "white")
        textpos = text.get_rect(centerx=window.get_width() / 2, y=10)
        window.blit(text, textpos)
    else:
        # Paddles
        paddle_a = pygame.Rect(0, 0, 10, 80)
        paddle_a.center = (screen_x(20), latest_state["pa"])
        paddle_b = pygame.Rect(0, 0, 10, 80)
        paddle_b.center = (screen_x(FIELD_W - 20), latest_state["pb"])

        pygame.draw.rect(window, "white", paddle_a)
        pygame.draw.rect(window, "white", paddle_b)

        # Ball
        ball_x, ball_y = latest_state["ball"]
        pygame.draw.circle(
            window, "white", center=(screen_x(ball_x), ball_y), radius=5
        )

        # Scores
        player_a_score = font.render(str(latest_state["sa"]), True, "white")
        player_b_score = font.render(str(latest_state["sb"]), True, "white")
        window.blit(player_b_score, player_b_score.get_rect(center=(window.get_width() / 4, 35)))  # B on the left, A on the right
        window.blit(player_a_score, player_a_score.get_rect(center=(window.get_width() * 3 / 4, 35)))

        # Phase message
        phase = latest_state["phase"]
        if phase == "lobby":
            status = f"A: {'ready' if ready['A'] else 'not ready'}    B: {'ready' if ready['B'] else 'not ready'}"
        elif phase == "paused":
            status = "PAUSED"
        elif phase == "over":
            status = ("A" if latest_state["sa"] > latest_state["sb"] else "B") + " wins!"
        else:
            status = ""
        text = font.render(status, True, "white")
        window.blit(text, text.get_rect(centerx=window.get_width() / 2, y=140))

        # Leaderboard between matches
        if phase in ("lobby", "over"):
            title = font.render("Longest rallies", True, "white")
            window.blit(title, title.get_rect(centerx=window.get_width() / 2, y=200))
            for i, row in enumerate(board[:5]):
                line = font.render(
                    f"{row['rally']} hits  (match {row['match_id']})", True, "white"
                )
                window.blit(
                    line, line.get_rect(centerx=window.get_width() / 2, y=240 + i * 32)
                )

        # Command button, or a notice while the TCP link is down
        if tcp_sock is None:
            label = font.render("Connecting...", True, "gray")
        else:
            pygame.draw.rect(window, "white", button, 2)
            label = font.render(COMMANDS.get(phase, "").capitalize(), True, "white")
        window.blit(label, label.get_rect(center=button.center))

    ### Put code you want to run every frame above this!

    pygame.display.flip()

    clock.tick(30)


pygame.quit()
