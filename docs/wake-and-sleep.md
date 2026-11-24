# Wake and sleep

## Getting them to work

- Enable Wake-on-LAN in the BIOS (often: disable ErP, enable resume by PCI-E) and on the network card (`ethtool -s <nic> wol g` on Linux; "Wake on Magic Packet" on Windows).
- On Windows, turn off Fast Startup, or wake from a full shutdown will not work.
- Use your subnet's broadcast address (for example `192.168.1.255`) if the default `255.255.255.255` does not reach the machine.
- The model server must start at boot without anyone logging in.
- Test each half on its own with `idler wake <node>` and `idler sleep <node>` before relying on it.

## Using a hardware controller

The `url` hooks fit a controller that presses the PC's power button, such as [Sparkplug](https://github.com/ashishkrishnan/sparkplug). On a dual-boot machine it also picks the OS:

```yaml
nodes:
  gaming-pc:
    endpoint: http://192.168.0.10:11434/v1
    wake:
      url: http://sparkplug/wake
      params: {os: ubuntu}
      headers: {Authorization: "Bearer ${SPARKPLUG_TOKEN}"}   # only if the controller has a token set
      status_url: http://sparkplug/status
      restart_url: http://sparkplug/restart                   # optional, see below
      timeout: 5m
    shutdown:
      via: url
      url: http://sparkplug/shutdown
      headers: {Authorization: "Bearer ${SPARKPLUG_TOKEN}"}
      after_idle: 10m
```

- **Replies.** A hook that answers `409` (already on) or `429` (busy or cooling down) is not an error. Idler keeps resending until the endpoint answers or the wake times out, so a job that arrives during the controller's cooldown starts once the cooldown ends.
- **`status_url`.** Before waking, Idler asks the controller whether the PC is powered. If it is on but the endpoint is down, Idler sends no wake, shows the node as `no_endpoint`, alerts once, and checks again every minute. It expects JSON with `target.power` set to `on` or `off`.
- **`restart_url`.** Opt-in. When the PC is on without its endpoint (for example, booted into Windows), a job is waiting, and the agent on that OS reports the machine idle, Idler asks the controller to restart it into the OS named in `params`. It never does this without a live agent report, or while the agent says the machine is in use. Unsaved work in the other OS can be lost, and after the job the PC is shut down, not returned to the other OS. `restart_timeout` (default 8m) is how long Idler waits for the endpoint.
- **Suspend.** Use the controller's shutdown, or a full power-off, not suspend. A controller that selects the OS by typing into the boot menu cannot tell suspended from off, and would type into the resumed session.
- **Agent on the other OS.** Run it there too. While it reports, Idler knows the machine is on without asking the controller, and it is what makes `restart_url` usable.
- **Wake-on-LAN** works too: set `wake.mac` to the controller's virtual MAC for the OS you want.
