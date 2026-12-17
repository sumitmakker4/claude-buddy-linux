# Claude Buddy for Linux

A small animated buddy that lives on your Linux desktop and shows what your [Claude Code](https://claude.com/claude-code) sessions are doing, so you can work on something else and look over only when one needs you.

*Unofficial community project. Not made by, affiliated with or endorsed by Anthropic; "Claude" and "Claude Code" are Anthropic's trademarks. Inspired by [claude-buddy](https://github.com/shivamsingh262/claude-buddy) for macOS.*

![Every avatar in every state](docs/avatars.png)

| State | When | What the buddy does |
|---|---|---|
| Idle | nothing happening | dozes, "z"s drift up |
| Working | you sent a prompt | bobs, typing dots, blue `>_` |
| Needs you | permission prompt or question | hops, waves, red glow, **Need you! · Bash** bubble, badge count |
| Done | Claude finished | jumps with confetti, **Done! · project** bubble |
| Oops | Claude stopped on an error | shakes, X eyes, **Oops!** bubble |

With several sessions running, the buddy shows the most urgent one, and a red badge counts the sessions waiting on you.

## The panel

Click the buddy (or open **Claude Buddy** from your app launcher) to open the panel:

- **Preview** your buddy in every state
- **Choose your buddy**: Pebble (mint blob), Tofu (soft cube), Blip (little ghost), Ember (flame), Pudding (caramel custard)
- **Size** slider from 60% to 200%; bubbles and text scale with the buddy
- **Behaviour**: show/hide the buddy, desktop notifications, sounds, start at login (notifications and sounds are off by default)
- **Sessions**: every Claude Code session and its state

Drag the buddy to move it; its position, avatar and size are remembered.

<img src="docs/panel.png" width="420" alt="The Claude Buddy panel">

## Install

Requires Python 3 with GTK 3 (`python3-gi`), `jq` and `curl`, which most Ubuntu/Debian/Fedora desktops already have.

```bash
git clone https://github.com/sumitmakker4/claude-buddy-linux.git
cd claude-buddy-linux
./install.sh
```

`install.sh` backs up `~/.claude/settings.json`, adds the hook to it, adds an app launcher, makes the buddy start at login and starts it. New Claude Code sessions then show up on the buddy.

```bash
./demo.sh        # plays every state with fake events
./uninstall.sh   # removes only this app's hooks, the launcher and autostart
```

Optional: `sudo apt install python3-gi-cairo` lets GTK draw directly, which uses less CPU.

## How it works

- `hook.sh` is a Claude Code hook. It sends only the event name, session id, working folder, notification type/message, tool name and error type to `http://127.0.0.1:47822`, in the background, and always exits 0 with no output, so it can't slow down or break Claude Code. Prompts, tool inputs and tool output never leave it.
- `buddy.py` listens on `127.0.0.1` only, tracks sessions and draws the buddy with cairo. `panel.py` is the settings panel.
- Settings live in `~/.config/claude-buddy-linux/config.json`.
- On GNOME Wayland the buddy runs through XWayland (`GDK_BACKEND=x11`), because Wayland doesn't let apps keep a window on top.
- Change the port with `CLAUDE_BUDDY_PORT` (set it for both the app and Claude Code).

## License

MIT
