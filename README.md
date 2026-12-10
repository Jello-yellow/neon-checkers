# Neon Checkers

![Neon Checkers game](docs/screenshot.png)

A neon checkers game for Windows, built with Python and Tkinter. It is one Python file.

## HTML5 version

`index.html` is the browser version of the same game. It keeps the board, rules, power-ups, the 4 AI levels, the player profile, friends, chat, sound and rematch.

Serve this folder, then open the page:

```bash
python -m http.server 8000
```

Open `http://localhost:8000/`. Use the same address each time. The browser saves the profile and friend codes for that address.

Network play in the browser:

- **LOCAL WI-FI** finds hosts opened in other windows of the same browser. Open the page in a second window, press **HOST LAN GAME** in one window, then **JOIN SELECTED** in the other. The local host code comes from the player profile, so a saved local friend works in a later session.
- **INTERNET PLAY** uses a direct WebRTC connection. A public WebTorrent tracker relays the connection handshake. The host presses **HOST INTERNET GAME** and copies the `NCF#...` share address. The other player pastes it and presses **JOIN GAME**. The address stays the same for that profile. No reply code is needed.

The browser version uses public STUN and WebTorrent tracker services. Internet play will not connect when those services are blocked. The desktop version uses TCP port 5555 and UDP port 5556. A web page cannot open raw TCP ports, so the browser version uses browser channels instead. It also saves the profile in the browser, not in `~/.neon_checkers`.

## Download

[Download NeonCheckers.exe](https://raw.githubusercontent.com/Jello-yellow/neon-checkers/main/dist/NeonCheckers.exe) (about 12 MB)

The exe is one file. No install is needed. Windows may show a SmartScreen warning because the file is not signed. Choose **More info**, then **Run anyway**.

## Run from source

You need Python 3.10 or newer with Tkinter. Tkinter comes with the normal Windows Python installer. No other packages are needed.

```bash
python modern_checkers_lan-v10.py
```

## Build the exe

You need Windows and PyInstaller.

```bash
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean NeonCheckers.spec
```

The result is `dist/NeonCheckers.exe`. The spec includes the game icon.

## Features

- Single player against an AI at Easy, Medium, Hard, or Insane. The game picks your color at random for each game and rematch. Red moves first.
- Local Wi-Fi play with automatic host discovery.
- Internet play. The host gets a share address and game code. The other player joins with the address.
- Power-up tiles: Boost, Shield, Portal, and Bomb.
- Friends. Save players you have faced and challenge them later. A saved friend keeps working after a new share code or local address.
- In-game chat for network games, sound effects, and a win/loss record.
- Neon game board and UI.

## How to play

1. Pick a mode on the main menu: Single Player, Local Wi-Fi, or Internet.
2. Click one of your pieces, then click a green move square or an orange capture square.
3. A capture with another jump continues the multi-jump. Click **END MULTI-JUMP** to pass the turn.
4. A piece that reaches the back row becomes a king.
5. A power-up tile activates when a piece lands on it.

## Network play

The game connects directly. It has no game server. For a direct challenge, the other player must host. A saved friend is checked by profile id, so a new share code does not break the challenge. For internet play, send the host's share address to the other player. The desktop game still uses the saved public address for an internet challenge. If your friend's public IP changes, save the new address. The browser version uses a stable room address instead.
