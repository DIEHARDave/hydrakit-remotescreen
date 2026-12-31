# HydraKit Remote Screen for the Sovol M1D

> **EXPERIMENTAL.** The picture, a tap and the link in Mainsail worked on a real
> M1D, in an earlier version. The HelixScreen handover was added later and
> passed on an emulated M1D.

Shows the Sovol M1D's touchscreen in a web browser. With taps switched on, a
click on the page taps the printer's screen.

Open `http://<printer-ip>:8092/`, or click **Remote screen** in Mainsail's
sidebar.

It is one Python file that uses only the standard library. It reads the screen
from `/dev/fb0` and writes taps to `/dev/input/event4`. Sovol's Klipper,
Moonraker and screen programs are not changed or restarted.

## Install

With [HydraKit](https://github.com/DIEHARDave/hydrakit): run `PLUGINS` in
Mainsail's console, turn on **Remote Screen** and click **Save**.

By hand, over SSH as `sovol`:

```sh
git clone https://github.com/DIEHARDave/hydrakit-remotescreen ~/hydrakit-remotescreen
~/hydrakit-remotescreen/install.sh
```

## Settings

`remote_screen.cfg` in Mainsail's config files:

| Setting | Values | Default |
|---|---|---|
| `taps` | `on`, `off` | `off` (view only). Applies at once |
| `mainsail_link` | `on`, `off` | `on`: the link in Mainsail's sidebar. Applies within a minute |
| `port` | number | `8092`. Needs a restart of the printer |
| `rotate` | `0`, `90`, `180`, `270` | `90`. Needs a restart of the printer |

**The page has no password.** Anyone on your network can open it, and can tap
the printer's screen while `taps` is `on`.

## With HelixScreen

Remote Screen is for Sovol's own screen. HelixScreen shares its screen itself
(Settings > Connection > Screen Sharing), so with HelixScreen installed:

- Remote Screen turns itself off and takes its link out of Mainsail's sidebar.
- HydraKit turns on HelixScreen's screen sharing, **with remote control**. The
  screen is then in Mainsail as the webcam **HelixScreen Screen**, or at
  `http://<printer-ip>/helixscreen/screen/`. HydraKit does this once: if you
  turn sharing off on the screen later, it stays off.

When HelixScreen is removed, Remote Screen comes back.

Without HydraKit, Remote Screen still turns itself off, but you turn on
HelixScreen's sharing yourself. After you remove HelixScreen, restart the
printer to get Remote Screen back.

## Uninstall

Turn it off in `PLUGINS`, or run `~/hydrakit-remotescreen/uninstall.sh` and
delete the folder. `remote_screen.cfg` is kept if you changed it.

## License

GPL-3.0.
