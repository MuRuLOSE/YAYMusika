# 🎶 Yamusika

> Readme on other languages: [Russian](/README.ru.md);

## 📖 Description

**Yamusika** is a console-based music player for Yandex Music, built with Python and a TUI (urwid). It supports browsing "Liked Tracks," searching, managing queues, playing "My Vibe" radio, and configuring auto-play, looping, and themes (dark, light, transparent). Features MPRIS integration with album art, compatible with Linux, including Hyprland.

## 🛠️ Tech Stack

- Python 3.12
- urwid (TUI)
- python-mpv (audio)
- yandex-music (API)
- python-mpris-server (MPRIS)
- asyncio (async operations)

## 🚀 Installation

### Method 1: GitHub Releases (Compiled Binary)
1. Visit [GitHub Releases](https://github.com/MuRuLOSE/yamusika/releases).
2. Download the latest compiled executable (built with PyInstaller).
3. Install MPV:
   - Arch Linux: `sudo pacman -S mpv`
   - Ubuntu/Debian: `sudo apt install mpv`
4. Configure Yandex Music token in `config.ini` in the same directory as the executable or via settings (`s`).
5. Run the executable:
   ```bash
   ./yamusika
   ```

### Method 2: Run Script
1. Clone the repository:
   ```bash
   git clone https://github.com/MuRuLOSE/yamusika.git
   cd yamusika
   ```
2. Install dependencies:
   ```bash
   pip install --upgrade urwid mpv python-mpris-server yandex-music
   ```
   Use Python 3.12.
3. Install MPV:
   - Arch Linux: `sudo pacman -S mpv`
   - Ubuntu/Debian: `sudo apt install mpv`
4. Configure Yandex Music token in `config.ini` or via settings (`s`).
5. Run the script:
   ```bash
   python yamusika.py
   ```

## 🎮 Usage

- `h`: Library
- `/`: Search
- `Tab`: Toggle library/queue
- `Enter`: Add track/search
- `p`: Play/pause
- `n`/`b`: Next/previous track
- `l`: Looping (off/track/queue)
- `w`: "My Vibe"
- `d`: Remove track
- `s`: Settings (Enter: save, Esc: cancel)
- `q`: Quit

## 📝 TODO

- [ ] Fix Media Integration:
  - Enhance MPRIS for Wayland (Hyprland, `waybar`).
  - Explore `playerctl`.
  - Verify album art display.
- [ ] Fix Auto-Play:
  - Test track transitions.
  - Address delays.
  - Log `eof-reached` issues.
- [x] Track time display (e.g., "2:30 / 4:00")
- [x] Themes (dark, light, transparent)
- [ ] Plugins (API for extensions)
- [x] Looping (via `l` key)
- [ ] Make better support for Windows
- [ ] Compile script for Windows
- [ ] Make better support for MacOS
- [ ] Compile script for MacOS
- [ ] Playlists support

## 📜 License

MIT License. See [LICENSE](/LICENSE).

## 📬 Contact

- Telegram: [MuRuLOSE](tg://resolve?domain=murulose)