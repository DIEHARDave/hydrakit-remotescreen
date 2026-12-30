#!/usr/bin/env python3
# Remote screen for the Sovol M1D: shows the printer's touchscreen in a
# browser and, when switched on, passes taps to it.
#
# Reads the panel's framebuffer (/dev/fb0) and writes touch events to the
# panel's input device (/dev/input/event4). Nothing of Sovol's is changed.
# Python standard library only.
#
# It is for Sovol's own screen. HelixScreen shares its screen itself, so with
# HelixScreen installed this takes its link out of Mainsail and exits for good
# (exit status 10, which the unit doesn't restart).
#
#   GET  /            the page
#   GET  /snapshot    the screen as a PNG, upright (ETag; 304 when unchanged)
#   GET  /status      {"taps": "on"|"off", "width", "height"}
#   POST /touch       {"type": "down"|"move"|"up", "x", "y"} in the picture's pixels
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import argparse
import fcntl
import json
import os
import socket
import struct
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = '/home/sovol'
CONFIG = HOME + '/printer_data/config/remote_screen.cfg'
NAVI = HOME + '/printer_data/config/.theme/navi.json'
HELIX_BIN = HOME + '/helixscreen/bin/helix-screen'
HELIX_UNIT = '/etc/systemd/system/helixscreen.service'
# The unit's RestartPreventExitStatus: stay stopped.
EXIT_HELIXSCREEN = 10

FBIOGET_VSCREENINFO = 0x4600
FBIOGET_FSCREENINFO = 0x4602

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>M1D screen</title>
<style>
  html, body { margin: 0; height: 100%; background: #111; color: #ccc;
    font: 14px system-ui, sans-serif; }
  body { display: flex; flex-direction: column; align-items: center; }
  #bar { padding: 6px 10px; }
  #bar b { color: #fff; }
  #s { flex: 1; min-height: 0; max-width: 100%; object-fit: contain;
    touch-action: none; user-select: none; -webkit-user-drag: none; }
</style></head>
<body>
<div id="bar"><b>M1D screen</b> <span id="mode"></span></div>
<img id="s" alt="The M1D's screen" draggable="false">
<script>
const img = document.getElementById('s'), mode = document.getElementById('mode');
let W = 854, H = 480, taps = false, tag = '';
async function status() {
  try {
    const s = await (await fetch('status', { cache: 'no-store' })).json();
    W = s.width; H = s.height; taps = s.taps === 'on';
    mode.textContent = taps ? '(taps on)' : '(view only)';
  } catch (e) { mode.textContent = '(no answer)'; }
}
status(); setInterval(status, 5000);
// a new picture as soon as the last one is in, if the screen changed
async function next() {
  let wait = 250;
  try {
    const r = await fetch('snapshot', { cache: 'no-store',
      headers: tag ? { 'If-None-Match': tag } : {}, signal: AbortSignal.timeout(8000) });
    if (r.status === 200) {
      tag = r.headers.get('ETag') || '';
      const old = img.src;
      img.src = URL.createObjectURL(await r.blob());
      if (old.startsWith('blob:')) URL.revokeObjectURL(old);
      wait = 80;
    } else if (r.status !== 304) throw new Error(r.status);
  } catch (e) { wait = 2000; }
  if (document.hidden) wait = 2000;
  setTimeout(next, wait);
}
next();
// the screen's pixel under the pointer (the picture is letterboxed)
function at(e) {
  const b = img.getBoundingClientRect();
  const k = Math.min(b.width / W, b.height / H);
  const x = (e.clientX - b.left - (b.width - W * k) / 2) / k;
  const y = (e.clientY - b.top - (b.height - H * k) / 2) / k;
  return [Math.max(0, Math.min(W - 1, Math.round(x))), Math.max(0, Math.min(H - 1, Math.round(y)))];
}
let down = false, last = 0;
// in order, one at a time (a release must not pass its press)
let queue = Promise.resolve();
const send = (type, e) => {
  if (!taps) return;
  const [x, y] = at(e);
  queue = queue.then(() => fetch('touch', { method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ type, x, y }) })).catch(() => {});
};
img.addEventListener('pointerdown', (e) => {
  down = true; send('down', e);
  try { img.setPointerCapture(e.pointerId); } catch (err) { /* moves still come over the picture */ }
  e.preventDefault();
});
img.addEventListener('pointermove', (e) => {
  if (!down || Date.now() - last < 40) return;
  last = Date.now(); send('move', e);
});
const up = (e) => { if (down) { down = false; send('up', e); } };
img.addEventListener('pointerup', up);
img.addEventListener('pointercancel', up);
</script></body></html>
"""


def helixscreen_installed():
    try:
        return os.path.getsize(HELIX_BIN) > 0 and os.path.exists(HELIX_UNIT)
    except OSError:
        return False


def read_config(path):
    """`name: value` lines; values are words (taps: on / off)."""
    out = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.split('#', 1)[0].strip()
                if ':' in line:
                    k, v = line.split(':', 1)
                    out[k.strip().lower()] = v.strip()
    except OSError:
        pass
    return out


# Monitor icon (Material Design "monitor")
NAVI_ICON = ("M21,16H3V4H21M21,2H3C1.89,2 1,2.89 1,4V16A2,2 0 0,0 3,18H10V20H8V22H16V20H14V18H21"
             "A2,2 0 0,0 23,16V4C23,2.89 22.1,2 21,2Z")
NAVI_TITLE = 'Remote screen'


def own_address():
    """The address this printer has on the network now."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))    # nothing is sent
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def mainsail_link(navi, port, want):
    """Keep one "Remote screen" entry in Mainsail's sidebar file (navi.json),
    pointing at this printer's current address; other entries are kept.
    Returns True when the file was changed."""
    try:
        with open(navi) as f:
            items = json.load(f)
        if not isinstance(items, list):
            return False        # not ours to repair
    except FileNotFoundError:
        items = []
    except (OSError, ValueError):
        return False
    new = [i for i in items if not (isinstance(i, dict) and i.get('title') == NAVI_TITLE)]
    if want:
        ip = own_address()
        if not ip:
            return False
        new.append({'title': NAVI_TITLE, 'href': 'http://%s:%d/' % (ip, port),
                    'target': '_blank', 'position': 87, 'icon': NAVI_ICON})
    if new == items:
        return False
    os.makedirs(os.path.dirname(navi), exist_ok=True)
    tmp = navi + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(new, f, indent=2)
        f.write('\n')
    os.replace(tmp, navi)
    return True


class Screen:
    """The panel: its framebuffer and its touch device."""

    def __init__(self, fb, touch, rotate):
        self.fb_path, self.touch_path, self.rotate = fb, touch, rotate
        self.lock = threading.Lock()
        self.touch_lock = threading.Lock()
        self.png = ('', b'')
        self.down_at = 0.0
        self.geometry()

    def geometry(self):
        fd = os.open(self.fb_path, os.O_RDONLY)
        try:
            v = fcntl.ioctl(fd, FBIOGET_VSCREENINFO, bytes(160))
            f = fcntl.ioctl(fd, FBIOGET_FSCREENINFO, bytes(80))
        finally:
            os.close(fd)
        (self.w, self.h, _, _, _, self.yoffset, self.bpp) = struct.unpack_from('7I', v, 0)
        # red, green, blue: {offset, length, msb_right}, after 8 u32
        self.rgb_at = [struct.unpack_from('I', v, 32 + 12 * i)[0] // 8 for i in range(3)]
        # struct fb_fix_screeninfo: id[16], smem_start (ulong), smem_len,
        # type, type_aux, visual, xpanstep, ypanstep, ywrapstep (u16 x3,
        # padded), line_length
        ulong = struct.calcsize('L')
        self.stride = struct.unpack_from('I', f, 16 + ulong + 4 * 4 + 8)[0]
        if self.bpp != 32:
            raise SystemExit('remote-screen: %d bits per pixel is not supported' % self.bpp)
        if self.stride < self.w * 4 or self.stride > self.w * 4 + 4096:
            self.stride = self.w * 4
        return self.yoffset

    @property
    def size(self):
        """The picture's size as sent, after turning."""
        return (self.h, self.w) if self.rotate in (90, 270) else (self.w, self.h)

    def raw(self):
        """The page the panel shows now, as it is in memory."""
        fd = os.open(self.fb_path, os.O_RDONLY)
        try:
            v = fcntl.ioctl(fd, FBIOGET_VSCREENINFO, bytes(160))
            yoff = struct.unpack_from('I', v, 20)[0]
            n = self.stride * self.h
            return os.pread(fd, n, yoff * self.stride)
        finally:
            os.close(fd)

    def snapshot(self):
        with self.lock:
            a = self.raw()
            tag = '"%08x"' % zlib.crc32(a)
            if self.png[0] != tag:
                self.png = (tag, self._png(a))
            return self.png

    def _png(self, a):
        w, h = self.w, self.h
        if self.stride != w * 4:    # drop each row's padding
            a = b''.join(a[y * self.stride:y * self.stride + w * 4] for y in range(h))
        r, g, b = self.rgb_at
        rgb = bytearray(w * h * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = a[r::4], a[g::4], a[b::4]
        rows = []
        if self.rotate == 90:
            # the panel's columns, last row first, are the picture's rows
            for x in range(w):
                row = bytearray(h * 3)
                for c in range(3):
                    row[c::3] = rgb[x * 3 + c::w * 3][::-1]
                rows.append(b'\0' + row)
        elif self.rotate == 270:
            for x in range(w - 1, -1, -1):
                row = bytearray(h * 3)
                for c in range(3):
                    row[c::3] = rgb[x * 3 + c::w * 3]
                rows.append(b'\0' + row)
        elif self.rotate == 180:
            for y in range(h - 1, -1, -1):
                row = bytearray(w * 3)
                line = rgb[y * w * 3:(y + 1) * w * 3]
                for c in range(3):
                    row[c::3] = line[c::3][::-1]
                rows.append(b'\0' + row)
        else:
            for y in range(h):
                rows.append(b'\0' + rgb[y * w * 3:(y + 1) * w * 3])
        pw, ph = self.size

        def chunk(kind, body):
            return (struct.pack('>I', len(body)) + kind + body
                    + struct.pack('>I', zlib.crc32(kind + body)))
        return (b'\x89PNG\r\n\x1a\n'
                + chunk(b'IHDR', struct.pack('>IIBBBBB', pw, ph, 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(b''.join(rows), 1)) + chunk(b'IEND', b''))

    def to_panel(self, x, y):
        """A pixel of the picture as sent -> the panel's own pixel."""
        w, h = self.w, self.h
        pw, ph = self.size
        x, y = max(0, min(pw - 1, int(x))), max(0, min(ph - 1, int(y)))
        if self.rotate == 90:
            return y, h - 1 - x
        if self.rotate == 270:
            return w - 1 - y, x
        if self.rotate == 180:
            return w - 1 - x, h - 1 - y
        return x, y

    def events(self, kind, x, y):
        """What the gt9xx driver (no slots) reports for a finger."""
        if kind == 'up':
            ev = [(1, 0x14a, 0), (0, 2, 0), (0, 0, 0)]
        else:
            px, py = self.to_panel(x, y)
            ev = [(1, 0x14a, 1), (3, 0x35, px), (3, 0x36, py), (3, 0x30, 40),
                  (3, 0x32, 40), (3, 0x39, 0), (0, 2, 0), (0, 0, 0)]
        t = time.time()
        return b''.join(struct.pack('@llHHi', int(t), int(t % 1 * 1e6), *e) for e in ev)

    def touch(self, kind, x, y):
        with self.touch_lock:
            if kind == 'down':
                self.down_at = time.monotonic()
            elif kind == 'up':      # a click shorter than the panel's scans is lost
                time.sleep(max(0.0, self.down_at + 0.08 - time.monotonic()))
            ev = self.events(kind, x, y)
            fd = os.open(self.touch_path, os.O_WRONLY)
            try:
                os.write(fd, ev)
            finally:
                os.close(fd)


def main():
    ap = argparse.ArgumentParser(description="Remote screen for the Sovol M1D")
    ap.add_argument('--config', default=CONFIG)
    ap.add_argument('--remove-link', action='store_true',
                    help="take the link out of Mainsail's sidebar and exit")
    args = ap.parse_args()
    cfg = read_config(args.config)
    port = int(cfg.get('port', '8092'))
    navi = cfg.get('mainsail_navi', NAVI)

    def stand_down():
        print("remote-screen: HelixScreen is installed and shares the screen itself; "
              "this one is only for Sovol's screen. Exiting.", flush=True)
        try:
            mainsail_link(navi, port, False)
        except OSError as e:
            print('remote-screen: Mainsail link: %s' % e, flush=True)
        os._exit(EXIT_HELIXSCREEN)      # also from a thread

    if args.remove_link:
        mainsail_link(navi, port, False)
        return
    if helixscreen_installed():
        stand_down()
    screen = Screen(cfg.get('framebuffer', '/dev/fb0'),
                    cfg.get('touch_device', '/dev/input/event4'),
                    int(cfg.get('rotate', '90')))

    def taps():     # read each time: switching needs no restart
        return read_config(args.config).get('taps', 'off').lower() == 'on'

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a):
            pass

        def _send(self, code, body=b'', ctype='application/json', **headers):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split('?')[0].rstrip('/').rsplit('/', 1)[-1]
            if path == 'snapshot':
                try:
                    tag, png = screen.snapshot()
                except OSError as e:
                    return self._send(503, json.dumps({'error': str(e)}).encode())
                if self.headers.get('If-None-Match') == tag:
                    return self._send(304, ETag=tag)
                return self._send(200, png, 'image/png', ETag=tag)
            if path == 'status':
                w, h = screen.size
                return self._send(200, json.dumps(
                    {'taps': 'on' if taps() else 'off', 'width': w, 'height': h}).encode())
            if path in ('', 'screen', 'index.html'):
                return self._send(200, PAGE.encode(), 'text/html; charset=utf-8')
            self._send(404, b'{}')

        def do_POST(self):
            path = self.path.split('?')[0].rstrip('/').rsplit('/', 1)[-1]
            n = int(self.headers.get('Content-Length') or 0)
            body = self.rfile.read(n) if 0 < n < 4096 else b''
            if path != 'touch':
                return self._send(404, b'{}')
            # A web page from elsewhere can post without asking only as a form
            # or as text, so it can't tap the printer's screen.
            if self.headers.get_content_type() != 'application/json':
                return self._send(415, b'{"error": "send application/json"}')
            if not taps():
                return self._send(403, b'{"error": "taps are off"}')
            try:
                t = json.loads(body)
                if t['type'] not in ('down', 'move', 'up'):
                    raise ValueError(t['type'])
                screen.touch(t['type'], t.get('x', 0), t.get('y', 0))
            except (ValueError, KeyError, TypeError) as e:
                return self._send(400, json.dumps({'error': str(e)}).encode())
            except OSError as e:
                return self._send(503, json.dumps({'error': str(e)}).encode())
            self._send(200, b'{}')

    def keep_link():    # the address can change (DHCP): looked at once a minute
        while True:
            if helixscreen_installed():     # installed since the start
                stand_down()
            c = read_config(args.config)
            try:
                if mainsail_link(navi, port, c.get('mainsail_link', 'on').lower() == 'on'):
                    print('remote-screen: Mainsail link updated', flush=True)
            except OSError as e:
                print('remote-screen: Mainsail link: %s' % e, flush=True)
            time.sleep(60)
    threading.Thread(target=keep_link, daemon=True).start()
    server = ThreadingHTTPServer((cfg.get('listen', '0.0.0.0'), port), Handler)
    server.daemon_threads = True
    print('remote-screen: %dx%d panel, picture %dx%d, port %d, taps %s'
          % (screen.w, screen.h, *screen.size, port, 'on' if taps() else 'off'), flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
