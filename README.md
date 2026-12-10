# Neon Checkers

![Neon Checkers game](docs/screenshot.png)

A neon checkers game for Windows, built with Python and Tkinter. It is one Python file.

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
- Friends. Save players you have faced and challenge them later.
- In-game chat for network games, sound effects, and a win/loss record.
- Neon game board and UI.

## How to play

1. Pick a mode on the main menu: Single Player, Local Wi-Fi, or Internet.
2. Click one of your pieces, then click a green move square or an orange capture square.
3. A capture with another jump continues the multi-jump. Click **END MULTI-JUMP** to pass the turn.
4. A piece that reaches the back row becomes a king.
5. A power-up tile activates when a piece lands on it.

## Network play

The game connects directly. It has no server. For a direct challenge, the other player must host at the saved address. For internet play, send the host's share address to the other player.
