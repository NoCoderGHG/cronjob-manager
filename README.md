# Cron Job Manager

A GTK3 frontend for your user crontab. Add, edit, enable/disable and remove cron jobs with friendly schedule presets — no more remembering cron syntax.

![Status: Linux-only](https://img.shields.io/badge/platform-Linux-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

## Features

- **Job list** — overview of all your cron jobs with human-readable schedule descriptions
- **Schedule presets** — Every minute, Every N minutes, Hourly, Daily, Weekly, Monthly, or fully Custom cron expressions
- **Enable/disable** — toggle jobs on or off without deleting them (via checkbox or button)
- **Labels** — give jobs a name for easy identification, stored as a comment above the entry
- **Safe editing** — reads and writes your crontab via `crontab -l` / `crontab -`; other lines (env vars, unrelated comments) are preserved
- **Multi-language** — English and German, switchable in the app with system language auto-detection

## Requirements

System packages (Debian/Ubuntu/Mint):

```
sudo apt install python3-gi gir1.2-gtk-3.0 cron
```

Fedora:
```
sudo dnf install python3-gobject gtk3 cronie
```

Arch:
```
sudo pacman -S python-gobject gtk3 cronie
```

## Installation

```
git clone https://github.com/NoCoderGHG/cronjob-manager.git
cd cronjob-manager
python3 cronjob_manager.py
```

No pip dependencies. No virtual environment needed.

## Configuration

Language preference is stored in `~/.config/cronjob-manager/config.json`.

## How it works

Jobs are read from and written to your personal crontab (`crontab -l` / `crontab -`). A job created or edited by this tool looks like:

```
# label: Daily backup
0 3 * * * /home/user/scripts/backup.sh
```

Disabling a job simply comments out its cron line (`#0 3 * * * ...`) while keeping the label, so it can be re-enabled later without retyping anything. Lines this tool doesn't recognize (environment variables, other comments) are left untouched.

## License

MIT — see [LICENSE](LICENSE).
