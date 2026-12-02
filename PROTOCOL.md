# Packet Pong — Wire Protocol

---

## 1. General Rules

### Encoding

- Every message is a **UTF-8 JSON object**.
- Every message has a `"t"` (type) field naming the message.
- Field names are short to keep UDP datagrams small.

### Framing

| Transport | Framing rule                                                                                                                               |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| UDP       | One JSON object per datagram. No delimiter needed — UDP preserves message boundaries.                                                      |
| TCP       | One JSON object per line, terminated by `\n` (newline-delimited JSON). A receiver buffers bytes until it sees `\n`, then parses that line. |

### Sequence numbers (UDP only)

- Every UDP message carries `"seq"`: an integer starting at 0 that increases by 1
  per message sent, per sender.
- Receivers use it to:
  - **Drop stale packets** — if `seq` ≤ the last one processed, ignore it (UDP can reorder).
  - **Measure loss** for the HUD network panel — gaps in `seq` are lost packets.
- `seq` resets to 0 when the sender restarts. A receiver that sees `seq` drop by
  more than 1000 treats it as a restart, not as an old packet.

### Coordinate system

The engine works in one logical field that spans both screens:

```
(0,0) ───────────────────────── x ─────────────────────────► (2048,0)
  │  Paddle A                                          Paddle B
  │  (x = 20)                                        (x = 2028)
  y
  │
  ▼
(0,600)                                                   (2048,600)
```

- Field: **2048 × 600** units, two 1024 × 600 Pi touchscreens side by side, so each
  HUD draws its half 1:1.
- All positions are **centers**, as floats rounded to 1 decimal place.
- Paddle: 10 × 80 units. Ball size: 10 units.
- **Each HUD mirrors the field** (screen x = `2048 − x − view_offset`) so that Player A
  is physically on the right: HUD A (HMI Pi A, right-hand screen) draws field
  x 0–1024 with `view_offset = 1024`, and HUD B (left-hand screen) draws field
  x 1024–2048 with `view_offset = 0`. The engine itself is unaware of the mirroring.

### Timing

| Rate                 | Applies to                                             |
| -------------------- | ------------------------------------------------------ |
| 30 Hz (every ~33 ms) | Joystick input (sockets 1–2), game state (sockets 3–4) |
| 1 Hz                 | HUD network panel refresh (computed locally, not sent) |
| On event             | All TCP messages (sockets 5, 6, 8)                     |

---

## 2. Sockets 1 & 2 — Joystick Input (UDP)

**Direction:** Sense HAT Pi → HMI Pi A engine
**Ports:** Player A → `192.168.5.52:9001`, Player B → `192.168.5.52:9002`

### `input`

```json
{ "t": "input", "p": "A", "seq": 1042, "dir": -1 }
```

| Field | Type               | Meaning                           |
| ----- | ------------------ | --------------------------------- |
| `p`   | `"A"` \| `"B"`     | Which player sent it              |
| `seq` | int                | Sequence number                   |
| `dir` | `-1` \| `0` \| `1` | `-1` = up, `0` = none, `1` = down |

**Rules**

- Sent at 30 Hz **even when `dir` is 0** — this doubles as a heartbeat.
- The engine treats a player as **disconnected** if no `input` arrives for 2 seconds.
- The engine checks that `p` matches the port (A on 9001, B on 9002) and drops mismatches.
- The controller sends the joystick's _current_ direction, not "middle press" events.
  The middle press is not used in v1.

---

## 3. Sockets 3 & 4 — Game State (UDP)

**Direction:** Engine → HUD
**Ports:** Player A HUD → `192.168.5.52:9101`, Player B HUD → `192.168.5.42:9102`

- HUD A runs on the same Pi as the engine, but the engine still sends to the Pi's LAN
  IP; Docker forwards the datagram to the HUD container's published port.
- HUD A binds `0.0.0.0:9101` and HUD B binds `0.0.0.0:9102` inside their containers;
  Compose publishes both ports (`"9101:9101/udp"`, `"9102:9102/udp"`).

### `state`

```json
{
  "t": "state",
  "seq": 5521,
  "phase": "playing",
  "ball": [403.5, 212.0],
  "pa": 240.0,
  "pb": 198.5,
  "sa": 3,
  "sb": 5,
  "rally": 7,
  "ctrl": { "A": true, "B": true }
}
```

| Field      | Type                 | Meaning                                                 |
| ---------- | -------------------- | ------------------------------------------------------- |
| `seq`      | int                  | Sequence number                                         |
| `phase`    | string               | See phase table below                                   |
| `ball`     | `[x, y]`             | Ball center                                             |
| `pa`, `pb` | float                | Paddle A / B center y                                   |
| `sa`, `sb` | int                  | Score A / B                                             |
| `rally`    | int                  | Hits in the current rally                               |
| `ctrl`     | `{A: bool, B: bool}` | Whether each player's controller is currently connected |

### Phases

| Phase     | Meaning                                    | HUD shows                                    |
| --------- | ------------------------------------------ | -------------------------------------------- |
| `lobby`   | Waiting for both players to press Ready    | Ready button, who is ready, rally board      |
| `serve`   | Short pause (1 s) before the ball launches | Ball centered, Pause button                  |
| `playing` | Ball in motion                             | Normal game, Pause button                    |
| `paused`  | A player pressed Pause                     | "PAUSED", Resume button                      |
| `over`    | Someone reached the winning score          | Winner, Rematch button, rally board          |

The HUD has one touch button at the top center whose label and command follow the
phase (Ready → Pause → Resume → Rematch).

**Rules**

- The **same `state` message** is sent to both HUDs (one `sendto` per HUD).
- The engine is **authoritative**: HUDs never move the ball or paddles themselves —
  they only draw the latest `state`.
- Sent at 30 Hz in **every** phase (including `lobby` and `paused`), so the HUD's
  packet-loss and connection-status readings stay live.
- A HUD shows "Waiting for engine..." until its first `state` arrives.
- Approximate size: ~150 bytes — far below the ~1400-byte safe UDP payload.

---

## 4. Sockets 5 & 6 — Lobby / Control (TCP)

**Direction:** Both ways. Both HUDs connect to the engine at `192.168.5.52:8000`
(`ENGINE_IP`), including HUD A on the same Pi.
**Framing:** newline-delimited JSON.

### Connection handshake

The first line a HUD sends after connecting must be:

```json
{ "t": "hello", "p": "A", "v": 1 }
```

The engine replies:

```json
{ "t": "welcome", "p": "A" }
```

or, on a bad version, duplicate player, or invalid `p`:

```json
{ "t": "error", "msg": "player A already connected" }
```

and then closes the connection.

### HUD → Engine commands

| Message            | Valid in phase     | Effect                                                                            |
| ------------------ | ------------------ | --------------------------------------------------------------------------------- |
| `{"t": "ready"}`   | `lobby`            | Marks this player ready. When both are ready → `serve`.                           |
| `{"t": "pause"}`   | `serve`, `playing` | → `paused`                                                                        |
| `{"t": "resume"}`  | `paused`           | → `serve`, only if both HUDs are connected (else error `waiting for other player`) |
| `{"t": "rematch"}` | `over`             | Marks this player as wanting a rematch. When both do → `lobby` with scores and ready flags reset. |

A command sent in the wrong phase gets `{"t": "error", "msg": "..."}` and is otherwise ignored.
The engine does **not** send a separate acknowledgement — the HUD sees the result
in the next `state` packet (e.g. `phase` changes to `paused`).

### Engine → HUD messages

| Message | When                                   | Example                                                                                     |
| ------- | -------------------------------------- | ------------------------------------------------------------------------------------------- |
| `lobby` | Whenever readiness changes             | `{"t": "lobby", "ready": {"A": true, "B": false}}`                                          |
| `board` | On connect, and after every match ends | `{"t": "board", "rows": [{"rally": 23, "match_id": 14, "at": "2026-11-10T11:20:00"}, ...]}` |
| `error` | Bad command                            | `{"t": "error", "msg": "cannot pause in lobby"}`                                            |

- `board.rows` holds at most 5 entries, sorted by `rally` descending.
- If the database is unreachable, the board query returns an empty list, and the
  engine sends that.

### Disconnects

- If a HUD's TCP connection drops during `serve` or `playing`, the engine switches
  to `paused`. If it drops in `lobby`, that player is marked not ready.
- HUDs reconnect every 2 seconds until the engine accepts them, then resend `hello`.

---

## 5. Socket 7 — Database Logging (TCP / MySQL)

**Direction:** Engine → Classroom NAS `192.168.5.254:3306` (MariaDB), database `Sandbox5`.
This socket uses the MySQL protocol through a client library, not a custom format.

| Event                                   | Database action                                                                          |
| --------------------------------------- | ---------------------------------------------------------------------------------------- |
| Match enters `serve` for the first time | `INSERT` into `matches` (`started_at`, `player_a`, `player_b`) — keep the new `match_id` |
| A point is scored                       | `INSERT` into `points` (`match_id`, `scored_at`, `scorer`, `rally_length`)               |
| Match enters `over`                     | `UPDATE matches` set `ended_at`, `score_a`, `score_b`, `winner`, `longest_rally`         |
| Match ends / engine start               | `SELECT` top 5 by `longest_rally` → send `board` to HUDs                                |

**Rules**

- Database work **never blocks the game loop.** The loop puts jobs on a queue, and a
  separate worker thread runs them and returns board rows on a second queue.
- If the NAS is unreachable, the failed write is logged and skipped (connection
  timeout 3 s), and the game keeps running. Failed writes are not retried.
- Credentials come from `.env` (`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASS`, `DB_NAME`) — never committed.

---

## 6. Socket 8 — LED Events (TCP)

**Direction:** Sense HAT Pi connects to engine at `192.168.5.52:9300`; engine sends events.
**Framing:** newline-delimited JSON.

### Handshake

Controller sends: `{"t": "hello", "p": "B", "v": 1}`
Engine replies: `{"t": "welcome", "p": "B"}` (or `error` + close, as on port 8000).

### Engine → Controller events

Events are already written **from that player's point of view**, so the controller
never has to work out whose goal it was.

| Message                              | LED matrix shows                                 |
| ------------------------------------ | ------------------------------------------------ |
| `{"t": "led", "ev": "goal_for"}`     | Green flash (0.5 s)                                              |
| `{"t": "led", "ev": "goal_against"}` | Red flash (0.5 s)                                                |
| `{"t": "led", "ev": "win"}`          | Green `W`                                                        |
| `{"t": "led", "ev": "lose"}`         | Red `L`                                                          |
| `{"t": "led", "ev": "paused"}`       | Yellow `P`                                                       |
| `{"t": "led", "ev": "clear"}`        | Blank (sent when a match starts, on resume, and on return to `lobby`) |

- Right after `welcome`, the engine sends the event for the current phase
  (`paused`, `win`/`lose`, or `clear`), so a reconnecting controller shows the right state.
- The controller does not send anything after `hello`.
- It reconnects every 2 seconds if the connection drops, and blanks the matrix when
  the connection drops or the controller stops.

---

## 7. Constants

These are defined at the top of `engine/game_engine.py`. `hud/hud.py` repeats
`FIELD_W` and the paddle/ball sizes, so change both files together.

| Name                                     | Value                                   |
| ---------------------------------------- | --------------------------------------- |
| `PROTOCOL_VERSION`                       | 1                                       |
| `FIELD_W`, `FIELD_H`                     | 2048, 600                               |
| `PADDLE_W`, `PADDLE_H`                   | 10, 80                                  |
| `PADDLE_X` (paddle offset from the edge) | 20                                      |
| `BALL_SIZE`                              | 10                                      |
| `BALL_SPEED`                             | 700 units/s at each serve               |
| `SPEEDUP`                                | ×1.05 per paddle hit                    |
| `MAX_SPEED`                              | 1500 units/s (horizontal), speed-up stops |
| `PADDLE_SPEED`                           | 400 units/s                             |
| `TICK_HZ`                                | 30                                      |
| `TIMEOUT_S` (UDP silence → disconnected) | 2                                       |
| `RECONNECT_S` (TCP retry interval)       | 2                                       |
| `WIN_SCORE`                              | 5                                       |
| `SERVE_DELAY_S`                          | 1                                       |

---

## 8. Decisions

- [x] Winning score: 5.
- [x] `player_a` / `player_b` in `matches`: fixed as `"A"` and `"B"`.
- [x] Screen layout: the HUDs mirror the field so Player A is on the right-hand screen.
