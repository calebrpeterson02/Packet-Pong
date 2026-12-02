# Packet-Pong

## Contents
1. [Project Overview](#1-project-overview)
2. [Functional Requirements](#2-functional-requirements)
3. [Non-Functional Requirements](#3-non-functional-requirements)
4. [Required Socket Allocation Table](#4-required-socket-allocation-table)
5. [UML Deployment Diagram](#5-uml-deployment-diagram)
6. [Project Testing](#6-project-testing)
7. [Appendix](#7-appendix)

---

## 1. Project Overview

### 1.1 Purpose
This project is intended for recreational purpose, expanding on the traditional pong
experience to provide a multiplayer atmosphere. This project is built for two players
connected through a personal screen and joystick. Although this project does not
revolutionize any particular real-world problem, it builds on the entertainment aspect
of a classic game. This design connects players across a local network, providing a
unique twist to the classic experience.

### 1.2 Scope
- **HMI Pi A (Table 5):** Runs the game engine (ball physics, collisions, scoring,
  match state) and Player A's screen.
- **HMI Pi B (Table 4):** Runs Player B's screen.
- **Sense HAT Pi A & B:** Read each player's joystick and show game events on the
  LED matrix.
- **Classroom NAS:** Stores match and point records in a MariaDB database; the
  longest-rally leaderboard is read from it.
- **Out of scope:** Moving the paddle with the IMU (gestures); playing against a CPU.

### 1.3 System Overview
Packet Pong is a two-player networked Pong game. Each player has an HMI Pi
(touchscreen) and a Sense HAT Pi (joystick + LED matrix). The game engine runs on
HMI Pi A and controls the ball, paddles, and score. Every service runs in its own
Docker container, started from the shared `docker-compose.yml`.

The two 1024×600 screens sit side by side and form one 2048×600 field. HMI Pi B
shows the left half and HMI Pi A shows the right half, so Player A's paddle is on
the right edge and Player B's is on the left.

| Node | Table | IP | Software (container) | Role |
|---|---|---|---|---|
| HMI Pi A | 5 | 192.168.5.52 | `engine/game_engine.py` (`engine`), `hud/hud.py` (`hud`) | Game engine + Player A's screen |
| HMI Pi B | 4 | 192.168.5.42 | `hud/hud.py` (`hud`) | Player B's screen |
| Sense HAT Pi A | 5 | 192.168.5.53 | `controller/controller.py` (`controller`) | Player A's joystick + LED matrix |
| Sense HAT Pi B | 4 | 192.168.5.43 | `controller/controller.py` (`controller`) | Player B's joystick + LED matrix |
| Classroom NAS | — | 192.168.5.254 | MariaDB (`Sandbox5`) | Stores match and point records |

---

## 2. Functional Requirements

1. **Sockets:** 8 raw TCP/UDP sockets (see [Section 4](#4-required-socket-allocation-table)).
   UDP for fast game data, TCP for data that must arrive. No WebSockets.
2. **Distributed software:** The engine runs on HMI Pi A; each HMI Pi runs the
   game screen; each Sense HAT Pi runs the controller.
3. **Physical input:** Each controller reads its joystick and sends it to the engine
   30 times per second. The paddle moves on screen with no noticeable delay. The LED
   matrix flashes green/red on goals, shows W/L at match end, and shows P when paused.
4. **Touchscreen UI:** Full-screen Pygame GUI redrawn 30 times per second, with one
   touch button that changes with the game phase (Ready → Pause → Resume → Rematch)
   and a network panel (packets/sec, packet loss %, connection status) updated every
   second.
5. **Remote logging:** The engine writes to the `Sandbox5` MariaDB database on the
   classroom NAS. A `matches` row is created per game and a `points` row per point.
   Both screens show a top-5 longest-rally board. The game keeps running if the
   database is unreachable.
6. **Docker:** Each service (`engine`, `hud`, `controller`) is built from its own
   Dockerfile and defined in one `docker-compose.yml`. Compose profiles pick which
   services a Pi starts. Containers use published ports (no host networking) and
   restart automatically after a crash or reboot.

### Database Schema
- **matches:** match_id, started_at, ended_at, player_a, player_b, score_a,
  score_b, winner, longest_rally
- **points:** point_id, match_id, scored_at, scorer (A/B), rally_length

Full table definitions are in [`schema.sql`](schema.sql).

---

## 3. Non-Functional Requirements

### 3.1 Version Control
- All code, config files, the Dockerfiles, and the compose file live in this repo.
- `main` always holds working code. Features are built on branches (e.g. `feature/hud`)
  and merged through pull requests after testing.
- Both partners commit their own work from their own GitHub accounts.
- **Every session:** `git pull` on each Pi at the start, and commit + `git push` from
  every Pi used at the end. No code is ever left only on a Pi.
- The NAS database login is kept in a `.env` file (listed in `.gitignore`), never on GitHub.

### 3.2 Ports
All project sockets use unprivileged ports (1025–65535); no privileged ports are needed.

| Port | Transport | Host | Purpose |
|---|---|---|---|
| 9001 | UDP | HMI Pi A | Player A joystick input |
| 9002 | UDP | HMI Pi A | Player B joystick input |
| 9101 | UDP | HMI Pi A | Game state to Player A's HUD |
| 9102 | UDP | HMI Pi B | Game state to Player B's HUD |
| 8000 | TCP | HMI Pi A | Lobby/control |
| 9300 | TCP | HMI Pi A | LED events |
| 3306 | TCP | Classroom NAS | MySQL database |

### 3.3 Network Interfaces
- All project traffic uses **eth0**. Inside their containers, servers and HUDs bind
  `0.0.0.0` (a container can't bind the Pi's own IP); Docker publishes each port on
  the Pi, so traffic still arrives on the Pi's eth0 IP.
- **wlan0 is not used.**
- No IP addresses, default routes, or interface settings are changed, so SSH access
  stays available on all four Pis.

### 3.4 Subnet Boundary
All traffic stays inside the classroom LAN **`192.168.5.0/24`**. Services only connect
to the fixed addresses in [Section 1.3](#13-system-overview); the project does no
scanning, discovery, or broadcasts.

### 3.5 CLI Verification (Expo Demo)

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

### 3.6 Startup (< 3 minutes from cold reboot)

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

---

## 4. Required Socket Allocation Table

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

Every connection uses the Pis' LAN IPs, even between the engine and HUD that share
HMI Pi A: the engine sends state to `192.168.5.52:9101` and the HUD connects to
`192.168.5.52:8000`. Docker forwards each one to the container's published port.

**Why UDP vs. TCP:** Sockets 1–4 send small, constant updates where speed matters
and a lost packet is replaced by the next one 33 ms later, so they use UDP.
Sockets 5–8 carry messages that must arrive (commands, saved scores, LED events),
so they use TCP for reliable delivery.

---

## 5. UML Deployment Diagram

Boxes inside a Pi are Docker containers. Dotted lines are physical eth0 cables to the
table switches; numbered arrows are the sockets from [Section 4](#4-required-socket-allocation-table)
(arrows point from client to server; TCP sockets carry data both ways).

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

---

## 6. Project Testing

### 6.1 Functional Requirements

| # | Functional Requirement | How We Tested It |
|---|---|---|
| 1 | The system uses 8 raw TCP/UDP sockets (UDP 9001, 9002, 9101, 9102; TCP 8000, 9300, 3306). There are no WebSockets. | During a match, ran `sudo ss -tunap` on HMI Pi A and checked that ports 9001, 9002, 8000, 9300 and the 3306 connection to the NAS were all there. Ran it on HMI Pi B and checked for 9102 and the connection to 8000. |
| 2 | Each Pi runs its own piece of the system in Docker. HMI Pi A runs the engine and HUD A, HMI Pi B runs HUD B, and each Sense HAT Pi runs a controller. | Ran `docker compose --profile ... up -d --build` on each Pi, then `docker compose ps` to check that each Pi was running only its own containers. |
| 3a | Each controller sends a joystick input packet to the engine over UDP 30 times per second. | Ran `sudo tcpdump -i eth0 -n udp port 9001` on HMI Pi A and saw about 30 packets per second coming from Sense HAT Pi A. Did the same with port 9002 for Sense HAT Pi B. |
| 3b | Moving the joystick up or down moves that player's paddle on the screen. | Held the joystick up and down on each Sense HAT and watched the paddle move. Let go and checked that it stopped. |
| 3c | If a controller stops sending for 2 seconds, its paddle stops moving. | Stopped the controller container while holding the joystick and checked that the paddle stopped instead of sliding off. |
| 3d | When a point is scored, the scorer's LED matrix flashes green and the other player's flashes red. | Let the ball get past each player and checked both LED matrices. |
| 3e | At the end of a match, the winner's LED matrix shows a green "W" and the loser's shows a red "L". | Played a match to 5 and checked both LED matrices. |
| 3f | When the game is paused, both LED matrices show a yellow "P". | Pressed Pause during a match and checked both LED matrices. |
| 4a | Each HMI Pi shows a full-screen Pygame HUD that redraws 30 times per second. | Started the HUD container on both Pis and checked that the game filled the touchscreen and the ball moved smoothly. |
| 4b | The playing field is split across the two screens: Player A sees the right half, Player B sees the left half. | Put the two screens side by side and watched the ball travel from one screen to the other. |
| 4c | One touch button sends the right command for the current phase: Ready, Pause, Resume or Rematch. | Tapped the button in the lobby, during play, while paused and after a match, and checked that the label and the game phase changed each time. |
| 4d | If the engine goes down, the HUD shows "Connecting..." and reconnects on its own. | Ran `docker restart engine` and checked that both HUDs showed "Connecting..." and then came back. |
| 4e | If a player's HUD disconnects during a match, the game pauses. | Stopped the HUD container on HMI Pi B mid-match and checked that the game paused. |
| 4f | Each HUD shows a network panel (packets/sec, packet loss %, connection status). | *TODO: add once the network panel is finished.* |
| 5a | The engine adds a `matches` row when a match starts and fills in the final score, winner and longest rally when it ends. | Played a match, then ran `SELECT * FROM matches ORDER BY match_id DESC LIMIT 1;` on the NAS and compared the row to the HUD. |
| 5b | The engine adds a `points` row for every point scored. | Ran `SELECT * FROM points WHERE match_id = <id>;` and checked that the number of rows matched the final score. |
| 5c | Both HUDs show the top 5 longest rallies from the database between matches. | Finished a match and checked that the leaderboard on both screens matched the database. |
| 5d | If the database can't be reached, the game keeps running. | Set `DB_HOST` in `.env` to a wrong address, restarted the engine, and checked that a full match could still be played. |
| 6a | Every part of the system is built from a Dockerfile in the repo and started with Docker Compose. | Ran `docker compose ps` on each Pi to see the containers built and running. |
| 6b | Containers restart automatically after a crash or a reboot. | Ran `docker kill engine` and checked that it came back with `docker compose ps`. Rebooted a Pi and checked that its containers came back up. |
| 6c | The database login is kept in a `.env` file that is not on GitHub. | Checked that `.env` is listed in `.gitignore` and does not appear in the GitHub repo. |

### 6.2 Non-Functional Requirements

| # | Non-Functional Requirement | How We Tested It |
|---|---|---|
| 1a | No code lives only on a Pi; everything needed to run the project is in the repo. | Cloned the repo fresh onto a Pi, added `.env`, and brought it up with `docker compose`. |
| 1b | Both partners commit from their own GitHub accounts. | Ran `git shortlog -sn` and checked that both partners had commits. |
| 1c | The database login is never on GitHub. | Ran `git ls-files` and checked that only `.env.sample` was tracked, not `.env`. |
| 2 | All project sockets use ports 1025–65535. | Ran `sudo ss -tunap` on each Pi during a match and checked that every project port was in range. |
| 3a | All project traffic uses eth0. | Ran `sudo tcpdump -ni eth0 udp port 9102` on HMI Pi B and saw state packets arriving from 192.168.5.52. |
| 3b | wlan0 is not used. | Ran `sudo tcpdump -ni wlan0 port 9001 or port 9102 or port 8000 or port 9300` during a match and saw no packets. |
| 3c | IP addresses and the default route are never changed, and SSH stays up. | Compared `ip -br addr show eth0` and `ip route \| grep default` before and after starting the containers, and stayed connected over SSH the whole time. |
| 4 | All traffic stays inside 192.168.5.0/24, with no scanning or broadcasts. | Ran `sudo ss -tunap` during a match and checked that every remote address was 192.168.5.x. |
| 5 | Every socket, PID and link can be shown live with `ss`, `lsof`, `ip`, `ethtool` and `ping`. | Ran every command in [Section 3.5](#35-cli-verification-expo-demo) on each Pi and checked the output. |
| 6a | The game is ready to play within 3 minutes of a cold reboot. | Rebooted all four Pis, ran `xhost +local:` on each HMI Pi, and timed until a match could start. Took __ seconds. |
| 6b | The Pis can boot in any order. | Started the Sense HAT Pis and HMI Pi B before HMI Pi A and checked that everything connected once the engine came up. |

---

## 7. Appendix

### 7.1 Build and Deploy

**First-time setup on each Pi:**
1. Install Docker (with the Compose plugin).
2. Clone this repo.
3. Create `.env` from `.env.sample` and fill in the NAS database login.
4. On HMI Pis only, run `xhost +local:` in the desktop session so the HUD container
   can draw on the screen.
5. Run that Pi's Compose command below.

**Start commands (one per Pi):**
```bash
# HMI Pi A: engine + Player A's HUD
docker compose --profile engine --profile hmi up -d --build
# HMI Pi B: Player B's HUD (its desktop is on X display :1)
PLAYER=B DISPLAY_NUM=1 docker compose --profile hmi up -d --build
# Sense HAT Pi A
docker compose --profile sensehat up -d --build
# Sense HAT Pi B
PLAYER=B docker compose --profile sensehat up -d --build
```

`PLAYER` (A/B, default A) and `DISPLAY_NUM` (the HUD's X display, default `0`) are
set in the shell when starting Compose, not in `.env`. After the first start, the
containers come back on their own after a crash or reboot (`restart: unless-stopped`).

**Stop:** `docker compose --profile <profile> down`

### 7.2 Source and Configuration Files

| File | Runs on | Purpose |
|---|---|---|
| [`engine/game_engine.py`](engine/game_engine.py) | HMI Pi A | Game engine: physics, scoring, match state, all engine sockets |
| [`engine/Dockerfile`](engine/Dockerfile) | HMI Pi A | Builds the `engine` image |
| [`hud/hud.py`](hud/hud.py) | HMI Pi A & B | Pygame touchscreen HUD |
| [`hud/Dockerfile`](hud/Dockerfile) | HMI Pi A & B | Builds the `hud` image |
| [`controller/controller.py`](controller/controller.py) | Sense HAT Pi A & B | Joystick input and LED events |
| [`controller/Dockerfile`](controller/Dockerfile) | Sense HAT Pi A & B | Builds the `controller` image |
| [`database/db.py`](database/db.py) | HMI Pi A (inside `engine`) | MariaDB inserts, updates and leaderboard query |
| [`schema.sql`](schema.sql) | Classroom NAS | Creates the `matches` and `points` tables |
| [`docker-compose.yml`](docker-compose.yml) | All Pis | Defines all three services and their profiles |
| [`.env.sample`](.env.sample) | All Pis | Template for `.env` (DB login, engine IP) |
| `*/requirements.txt` | — | Python packages for each image |
| [`PROTOCOL.md`](PROTOCOL.md) | — | Full message formats for every socket |
