# Packet-Pong

## Project Purpose:
This project is intended for recreational purpose, expanding on the traditional pong experience to provide a multiplayer atmosphere. This project is built for two players connected through a personal screen and joystick. Although this project does not revolutionize any particular real-world problem, it builds on the entertainment aspect of a classic game. This design connects players across a local network, providing a unique twist to the classic experience.

## Project Scope:
### HMI Pi Role (Services hosted, UI role, data processing): 
  * HMI PI (A): Runs the game engine; determines ball physics; handles score
  * HMI PI (B): Runs game state for player B
### Sense HAT Pi Role (Sensors/actuators polled, daemons hosted): 
  * Sense HAT Pi (A): Player A paddle input
  * Sense HAT Pi (B): Player B paddle input
### Remote Storage / Infrastructure Role (NAS Database, MQTT Broker, or SFTP/SCP Server): 
  * High score stored in NAS Database
### Out-of-Scope Boundaries (List 1–2 features your team is intentionally excluding to ensure completion by Week 15): 
  * Gesture manipulation of paddle using imu; playing against a cpu
## System Overview

Packet Pong is a two-player networked Pong game. Each player has an HMI Pi
(touchscreen) and a Sense HAT Pi (joystick + LED matrix). The game engine runs on
HMI Pi A and controls the ball, paddles, and score. Every service runs in its own
Docker container, started from the shared `docker-compose.yml`.

The two 1024×600 screens sit side by side and form one 2048×600 field. HMI Pi B
shows the left half and HMI Pi A shows the right half, so Player A's paddle is on
the right edge and Player B's is on the left.

| Node | Table | Software (container) | Role |
|---|---|---|---|
| HMI Pi A | 5 | `engine/game_engine.py` (`engine`), `hud/hud.py` (`hud`) | Game engine + Player A's screen |
| HMI Pi B | 4 | `hud/hud.py` (`hud`) | Player B's screen |
| Sense HAT Pi A | 5 | `controller/controller.py` (`controller`) | Player A's joystick + LED matrix |
| Sense HAT Pi B | 4 | `controller/controller.py` (`controller`) | Player B's joystick + LED matrix |
| Classroom NAS | — | MariaDB (`Sandbox5`) | Stores match and point records |

## Architecture / Socket Diagram

All four Pis and the NAS connect over **eth0** to the classroom switch on
`192.168.5.0/24`. Boxes inside a Pi are Docker containers; numbered arrows are the
sockets in the table below (arrows point from client to server; TCP sockets carry
data both ways).

```mermaid
flowchart LR
    subgraph SA["Sense HAT Pi A · 192.168.5.53 · Table 5"]
        ctrlA["controller container<br/>controller.py (PLAYER=A)<br/>joystick + LED matrix"]
    end
    subgraph SB["Sense HAT Pi B · 192.168.5.43 · Table 4"]
        ctrlB["controller container<br/>controller.py (PLAYER=B)<br/>joystick + LED matrix"]
    end
    subgraph HA["HMI Pi A · 192.168.5.52 · Table 5"]
        engine["engine container<br/>game_engine.py<br/>UDP 9001, 9002 · TCP 8000, 9300"]
        hudA["hud container<br/>hud.py (PLAYER=A)<br/>UDP 9101 · right-hand screen"]
    end
    subgraph HB["HMI Pi B · 192.168.5.42 · Table 4"]
        hudB["hud container<br/>hud.py (PLAYER=B)<br/>UDP 9102 · left-hand screen"]
    end
    nas[("Classroom NAS · 192.168.5.254<br/>MariaDB Sandbox5 · TCP 3306")]

    ctrlA -->|"1 · UDP 9001 · joystick input"| engine
    ctrlB -->|"2 · UDP 9002 · joystick input"| engine
    engine -->|"3 · UDP 9101 · game state"| hudA
    engine -->|"4 · UDP 9102 · game state"| hudB
    hudA -->|"5 · TCP 8000 · lobby/control"| engine
    hudB -->|"6 · TCP 8000 · lobby/control"| engine
    engine -->|"7 · TCP 3306 · match/point logging"| nas
    ctrlA -->|"8 · TCP 9300 · LED events"| engine
    ctrlB -->|"8 · TCP 9300 · LED events"| engine
```

## Socket Allocation

| Socket # | Transport | Server Node / IP / Port | Client Node / IP | Service / Component | Purpose & Payload Description |
|---|---|---|---|---|---|
| 1 | UDP | HMI Pi A `engine` · 192.168.5.52 · 9001 | Sense HAT Pi A `controller` · 192.168.5.53 | Joystick input A | Player A's joystick direction at 30 Hz, also a heartbeat (2 s silence = disconnected). One JSON datagram, ~50 B: `{"t":"input","p":"A","seq":1042,"dir":-1}` (`dir` −1 up / 0 / 1 down) |
| 2 | UDP | HMI Pi A `engine` · 192.168.5.52 · 9002 | Sense HAT Pi B `controller` · 192.168.5.43 | Joystick input B | Same as socket 1 for Player B (`"p":"B"`) |
| 3 | UDP | HMI Pi A `hud` · 192.168.5.52 · 9101 | HMI Pi A `engine` · 192.168.5.52 | Game state A | Full game state at 30 Hz in every phase. One JSON datagram, ~200 B: `{"t":"state","seq","phase","ball":[x,y],"pa","pb","sa","sb","rally","ctrl":{"A","B"}}` |
| 4 | UDP | HMI Pi B `hud` · 192.168.5.42 · 9102 | HMI Pi A `engine` · 192.168.5.52 | Game state B | Same `state` datagram as socket 3, sent to Player B's screen |
| 5 | TCP | HMI Pi A `engine` · 192.168.5.52 · 8000 | HMI Pi A `hud` · 192.168.5.52 | Lobby / control A | Newline-delimited JSON on events. HUD → engine: `hello` handshake, then `ready` / `pause` / `resume` / `rematch`. Engine → HUD: `welcome`, `lobby` (who is ready), `board` (top-5 longest rallies), `error` |
| 6 | TCP | HMI Pi A `engine` · 192.168.5.52 · 8000 | HMI Pi B `hud` · 192.168.5.42 | Lobby / control B | Same as socket 5 for Player B's HUD |
| 7 | TCP | Classroom NAS · 192.168.5.254 · 3306 | HMI Pi A `engine` · 192.168.5.52 | Database logging | MySQL protocol (mysql-connector), from a worker thread: `INSERT` a `matches` row at match start and a `points` row per point, `UPDATE matches` at match end, `SELECT` the top-5 longest rallies |
| 8 | TCP | HMI Pi A `engine` · 192.168.5.52 · 9300 | Sense HAT Pi A & B `controller` · 192.168.5.53, 192.168.5.43 | LED events | Newline-delimited JSON on events. Controller sends `hello`; engine sends `{"t":"led","ev":...}` with `goal_for` (green flash), `goal_against` (red flash), `win` (W), `lose` (L), `paused` (P), `clear` |

Full message formats are in [PROTOCOL.md](PROTOCOL.md).

Every connection uses the Pis' LAN IPs, even between the engine and HUD that share
HMI Pi A: the engine sends state to `192.168.5.52:9101` and the HUD connects to
`192.168.5.52:8000`. Docker forwards each one to the container's published port.

No WebSockets are used. All custom ports are in the unprivileged range (1025–65535).

**Why UDP vs. TCP:** Sockets 1–4 send small, constant updates where speed matters
and a lost packet is replaced by the next one 33 ms later, so they use UDP.
Sockets 5–8 carry messages that must arrive (commands, saved scores, LED events),
so they use TCP for reliable delivery.

## Functional Requirements

1. **Sockets:** 8 raw TCP/UDP sockets as listed above. UDP for fast game data,
   TCP for data that must arrive.
2. **Distributed software:** The engine runs on HMI Pi A; each HMI Pi runs the
   game screen; each Sense HAT Pi runs the controller.
3. **Physical input:** The joystick is read 30 times per second. Paddles move on
   both screens in under 100 ms. The LED matrix flashes green/red on goals and
   shows W/L at match end.
4. **Touchscreen UI:** Full-screen Pygame GUI redrawn 30 times per second from
   each player's side, with one touch button that changes with the game phase
   (Ready → Pause → Resume → Rematch) and a network panel
   (packets/sec, packet loss %, connection status) updated every second.
5. **Remote logging:** The engine writes to the `Sandbox5` MariaDB database on
   the classroom NAS. A `matches` row is created per game and a `points` row per
   point. Both screens show a top-5 longest-rally board. The game keeps running
   if the database is unreachable.
6. **Docker:** Each service (`engine`, `hud`, `controller`) is built from its own
   Dockerfile and defined in one `docker-compose.yml`. Compose profiles pick which
   services a Pi starts (`engine` + `hmi` on HMI Pi A, `hmi` on HMI Pi B, `sensehat`
   on the Sense HAT Pis). Containers use Docker's default network with published
   ports (no host networking) and restart automatically after a crash or reboot.
   `PLAYER` (A/B) and `DISPLAY_NUM` (the HUD's X display, default `0`) are set in
   the shell when starting Compose, e.g.
   `PLAYER=B DISPLAY_NUM=1 docker compose --profile hmi up -d --build`.
   The HUD draws on the Pi's desktop through X11, so `xhost +local:` must be run in
   the desktop session first.

## Database Schema

- **matches:** match_id, started_at, ended_at, player_a, player_b, score_a,
  score_b, winner, longest_rally
- **points:** point_id, match_id, scored_at, scorer (A/B), rally_length

## Non-Functional Requirements

### 1. Version Control
- All code, config files, the Dockerfiles, and the compose file live in this repo.
- `main` always holds working code. Features are built on branches (e.g. `feature/hud`)
  and merged through pull requests after testing.
- Both partners commit their own work from their own GitHub accounts.
- **Every session:** `git pull` on each Pi at the start, and commit + `git push` from
  every Pi used at the end. No code is ever left only on a Pi.
- The NAS database login is kept in a `.env` file (listed in `.gitignore`), never on GitHub.

### 2. Ports
All project sockets use unprivileged ports (1025–65535). No privileged ports are used,
so all services run as a normal user, not root.

| Port | Transport | Host | Purpose |
|---|---|---|---|
| 9001 | UDP | HMI Pi A | Player A joystick input |
| 9002 | UDP | HMI Pi A | Player B joystick input |
| 9101 | UDP | HMI Pi A | Game state to Player A's HUD |
| 9102 | UDP | HMI Pi B | Game state to Player B's HUD |
| 8000 | TCP | HMI Pi A | Lobby/control |
| 9300 | TCP | HMI Pi A | LED events |
| 3306 | TCP | Classroom NAS | MySQL database |

### 3. Network Interfaces
- All project traffic uses **eth0**. Inside their containers, servers and HUDs bind
  `0.0.0.0` (a container can't bind the Pi's own IP); Docker publishes each port on
  the Pi, so traffic still arrives on the Pi's eth0 IP.
- **wlan0 is not used.**
- No IP addresses, default routes, or interface settings are changed, so SSH access
  stays available on all four Pis.

### 4. Subnet Boundary
All traffic stays inside the classroom LAN **`192.168.5.0/24`**. Services only connect
to the fixed addresses below; the project does no scanning, discovery, or broadcasts.

| Node | IP |
|---|---|
| HMI Pi A (Table 5) | 192.168.5.52 |
| Sense HAT Pi A (Table 5) | 192.168.5.53 |
| HMI Pi B (Table 4) | 192.168.5.42 |
| Sense HAT Pi B (Table 4) | 192.168.5.43 |
| Classroom NAS | 192.168.5.254 |

### 5. CLI Verification (Expo Demo)

**Sockets and PIDs:**
```bash
# HMI Pi A
sudo ss -tunap | grep -E ':(8000|9001|9002|9101|9102|9300|3306)\b'
# HMI Pi B and Sense HAT Pis
sudo ss -tunap | grep -E ':(8000|9001|9002|9101|9102|9300)\b'
```

**Port ownership:**
```bash
sudo lsof -nP -i :8000 -i :9001 -i :9002 -i :9101 -i :9102 -i :9300 -i :3306
```

**Container → PID mapping:** Docker publishes each port through `docker-proxy`, so on
the host the commands above show `docker-proxy` as the owner of the listening ports.
These commands connect each port to the real Python process inside its container:
```bash
docker compose ps                 # running containers and their published ports
docker top engine                 # host PID of game_engine.py (use hud / controller on the other Pis)
# Sockets inside the container's network namespace, owned by the python PID shown by docker top
sudo nsenter -t "$(docker inspect -f '{{.State.Pid}}' engine)" -n ss -tunap
```

**Link and route health:**
```bash
ip -br addr show eth0     # eth0 is UP with the expected IP
ip route                  # default route unchanged, via eth0
ip -s link show eth0      # no errors or drops
ethtool eth0              # link detected, 1000 Mb/s, full duplex
ping -c 5 192.168.5.42    # HMI Pi B (repeat for .53, .43, and the NAS at .254)
```

**Traffic measurement** (install once with `sudo apt install tcpdump`):
```bash
# Packet rate: count datagrams for 10 s. Expect about 300 (30 per second).
sudo timeout 10 tcpdump -ni eth0 -q udp dst port 9102 | wc -l   # on HMI Pi B: game state from the engine
sudo timeout 10 tcpdump -ni eth0 -q udp dst port 9001 | wc -l   # on HMI Pi A: Player A's joystick input

# Payloads: print a few packets with their JSON contents
sudo tcpdump -ni eth0 -A -c 3 udp dst port 9102                 # on HMI Pi B: state datagrams
sudo tcpdump -ni eth0 -A tcp port 8000                          # on HMI Pi B: tap the button to see {"t": "ready"} etc.
sudo tcpdump -ni eth0 -A tcp port 9300                          # on a Sense HAT Pi: LED events when a goal is scored

# Byte and packet counters: run before and after a match and compare
ip -s link show eth0
```

### 6. Startup (< 3 minutes from cold reboot)

| Node | Component | Starts via |
|---|---|---|
| HMI Pi A | `engine` container | Docker Compose (`restart: unless-stopped`) |
| HMI Pi A & B | `hud` container | Docker Compose (`restart: unless-stopped`) |
| Sense HAT Pi A & B | `controller` container | Docker Compose (`restart: unless-stopped`) |

- **Target:** ready to play in about **90 seconds** after a cold reboot. All
  containers restart on their own; the one manual step is running `xhost +local:`
  in each HMI Pi's desktop session so the HUD container may draw on the screen.
  This is left manual on purpose: the Pis are shared classroom sandbox devices, so
  the project does not change their desktop or system settings (no autostart
  entries). The `hud` container retries until `xhost` has been run, then appears.
- Every program retries its connections until the others are up, so the Pis can
  start in any order.
- First-time setup on each Pi: install Docker, clone this repo, create `.env` from
  `.env.sample`, and run that Pi's Compose command (see the top of
  `docker-compose.yml`).
