# The agent

Run it on a machine to tell the hub when a person is using it. It uses only the Python standard library and opens no ports.

```bash
idler agent --hub http://192.168.1.10:8000 --node gaming-pc \
  --busy-process steam.exe --sleep-command "systemctl suspend"
```

| Signal | Windows | Linux | macOS |
| --- | --- | --- | --- |
| Keyboard and mouse (`--idle-after`, default 5m) | last input time | a graphical session that is active, unlocked and not idle | HID idle time |
| Full-screen app, game or presentation | yes | no | no |
| Named processes (`--busy-process`) | yes | yes | yes |
| GPU load (`--gpu-busy`, default 30%) | `nvidia-smi` | `nvidia-smi` | no |

GPU load alone is ignored while Idler has a job on that node, so its own work is not mistaken for a person. `idler agent --once` prints the current signals and exits.

`--sleep-command` is what runs when the hub asks the machine to sleep (`shutdown: via: agent`). The hub can only ask; the command is whatever you set locally. Examples: `systemctl suspend` on Linux, `shutdown /h` on Windows.

On a dual-boot machine, run the agent on the side without a model server too. The hub then sees the machine as in use, not asleep, and leaves it alone.

On Windows the agent must run in the logged-in user's session (a logon task, not a service) to see input and full-screen state.

## Installing it

The agent needs Python 3.11 or later and `pip install .` from a clone of this repository. Settings can be flags or environment variables: `IDLER_HUB`, `IDLER_NODE`, `IDLER_API_KEY`, `IDLER_SLEEP_COMMAND`, `IDLER_BUSY_PROCESSES` (comma-separated).

### Linux

```bash
mkdir -p ~/.config/idler ~/.config/systemd/user
cat > ~/.config/idler/agent.env <<'ENV'
IDLER_HUB=http://192.168.1.10:8000
IDLER_NODE=gaming-pc
IDLER_SLEEP_COMMAND=systemctl poweroff
ENV
cp deploy/idler-agent.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now idler-agent
loginctl enable-linger "$USER"
```

`enable-linger` keeps the agent running when nobody is logged in, which a headless machine needs. On a headless machine `systemctl poweroff` or `suspend` may ask for authorisation; allow it for your user with a polkit rule, or use `shutdown: via: command` on the hub with SSH instead.

### Windows

In PowerShell, as the user who uses the PC:

```powershell
.\deploy\install-agent.ps1 -Hub http://192.168.1.10:8000 -Node gaming-pc -Options "--busy-process steam.exe"
```

This registers a task that starts the agent, hidden, each time that user logs on. It has to run in the user's session; a Windows service cannot see keyboard, mouse or full-screen state. To remove it: `Unregister-ScheduledTask -TaskName "Idler agent"`.

### macOS

Run `idler agent ...` from a terminal or your own launch agent. There is no installer.

## Checking it

`idler agent --once` prints what the agent sees right now. On the hub, `idler nodes` shows each node's agent as `idle`, `in use: <reasons>`, or `-` when no report has arrived in the last 45 seconds.
