"""Telefon Gamepad - PC sunucusu.

Telefonlari (iPhone/Android) sanal Xbox 360 gamepad'e ya da klavye/fareye cevirir.
Ayni Wi-Fi uzerinden calisir; internet, uzak sunucu veya reklam yok.
"""
import asyncio
import datetime
import ipaddress
import json
import os
import secrets
import socket
import ssl
import sys
import time
from io import BytesIO
from pathlib import Path

from aiohttp import WSMsgType, web
import qrcode
import qrcode.image.svg

APP_NAME = "PadMate"
RES = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))  # .exe icinde de calissin
DATA = (Path(os.environ.get("APPDATA", Path.home())) / APP_NAME) if os.name == "nt" else Path.home() / ".telefon-gamepad"
DATA = Path(os.environ.get("GP_DATA", DATA))
DATA.mkdir(parents=True, exist_ok=True)
CFG_PATH = DATA / "config.json"


def _load_cfg():
    try:
        return json.loads(CFG_PATH.read_text("utf-8"))
    except Exception:
        return {}


cfg = _load_cfg()
if "token" not in cfg:
    # Elle yazmasi kolay olsun: karistirilan harfler (0/O, 1/I/L) yok
    cfg["token"] = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(6))
    CFG_PATH.write_text(json.dumps(cfg, indent=2), "utf-8")

# Anahtar kalici: telefonda "Ana Ekrana Ekle" ile kaydedilen kisayol sonraki seferlerde QR'siz acilir.
TOKEN = os.environ.get("TOKEN") or cfg["token"]
PORT = int(os.environ.get("PORT") or cfg.get("port", 8080))
HTTPS_PORT = int(os.environ.get("HTTPS_PORT") or cfg.get("https_port", 8443))
GRACE = float(os.environ.get("GRACE", "60"))  # kopan oyuncunun yeri kac saniye saklansin
MAX_PLAYERS = 4
COLORS = ["#4c8dff", "#ff5a52", "#3ccf6e", "#ffc83a"]  # Oyuncu 1 mavi, 2 kirmizi, 3 yesil, 4 sari
STEAM_GAMES = {"oc2": 728880, "itt": 1426210, "pummel": 880940}

# ---------------------------------------------------------------- gamepad
try:
    if os.environ.get("DRY"):
        raise ImportError("DRY modu istendi")
    import vgamepad as vg

    DRY = False
except Exception as e:  # Windows disinda / surucu yokken test modu
    vg = None
    DRY = True
    print(f"[TEST MODU] Sanal gamepad olusturulmayacak ({e})")

if vg:
    X = vg.XUSB_BUTTON
    BTN = {
        "A": X.XUSB_GAMEPAD_A, "B": X.XUSB_GAMEPAD_B, "X": X.XUSB_GAMEPAD_X, "Y": X.XUSB_GAMEPAD_Y,
        "LB": X.XUSB_GAMEPAD_LEFT_SHOULDER, "RB": X.XUSB_GAMEPAD_RIGHT_SHOULDER,
        "BACK": X.XUSB_GAMEPAD_BACK, "START": X.XUSB_GAMEPAD_START, "GUIDE": X.XUSB_GAMEPAD_GUIDE,
        "UP": X.XUSB_GAMEPAD_DPAD_UP, "DOWN": X.XUSB_GAMEPAD_DPAD_DOWN,
        "LEFT": X.XUSB_GAMEPAD_DPAD_LEFT, "RIGHT": X.XUSB_GAMEPAD_DPAD_RIGHT,
    }
else:
    BTN = {n: n for n in "A B X Y LB RB BACK START GUIDE UP DOWN LEFT RIGHT".split()}


class FakePad:
    def __init__(self):
        self.log = []

    def press_button(self, button): self.log.append(("press", button))
    def release_button(self, button): self.log.append(("release", button))
    def left_joystick_float(self, x_value_float, y_value_float): self.log.append(("ls", x_value_float, y_value_float))
    def right_joystick_float(self, x_value_float, y_value_float): self.log.append(("rs", x_value_float, y_value_float))
    def left_trigger_float(self, value_float): self.log.append(("lt", value_float))
    def right_trigger_float(self, value_float): self.log.append(("rt", value_float))
    def update(self): pass


# ---------------------------------------------------------------- klavye / fare (Windows SendInput)
# Oyunlar tarama kodlarini (scancode) okur; ikinci deger "extended key" bayragi.
SC = {
    "ESC": (0x01, 0), "TAB": (0x0F, 0), "Q": (0x10, 0), "W": (0x11, 0), "E": (0x12, 0), "R": (0x13, 0),
    "I": (0x17, 0), "A": (0x1E, 0), "S": (0x1F, 0), "D": (0x20, 0), "F": (0x21, 0), "C": (0x2E, 0),
    "ENTER": (0x1C, 0), "LCTRL": (0x1D, 0), "RCTRL": (0x1D, 1), "LSHIFT": (0x2A, 0), "RSHIFT": (0x36, 0),
    "LALT": (0x38, 0), "RALT": (0x38, 1), "SPACE": (0x39, 0),
    "UPARROW": (0x48, 1), "DOWNARROW": (0x50, 1), "LEFTARROW": (0x4B, 1), "RIGHTARROW": (0x4D, 1),
}

MOVE_A = {"UP": "W", "DOWN": "S", "LEFT": "A", "RIGHT": "D"}
MOVE_B = {"UP": "UPARROW", "DOWN": "DOWNARROW", "LEFT": "LEFTARROW", "RIGHT": "RIGHTARROW"}
# Overcooked 2'nin klavye bolme varsayilanlari (1. oyuncu sol taraf, 2. oyuncu sag taraf)
OC2_A = {**MOVE_A, "A": "LSHIFT", "X": "LCTRL", "B": "LALT", "Y": "E", "START": "ESC"}
OC2_B = {**MOVE_B, "A": "RSHIFT", "X": "RCTRL", "B": "RALT", "Y": "I", "START": "ESC"}
# Genel set (It Takes Two vb.): sag cubuk fareyi oynatir, RT sol tik, LT sag tik
GEN_A = {**MOVE_A, "A": "SPACE", "B": "Q", "X": "LSHIFT", "Y": "E", "RB": "F", "LB": "LCTRL",
         "RT": "MOUSE_L", "LT": "MOUSE_R", "START": "ESC", "BACK": "TAB", "mouse": True}
# Tuslari degistirmek istersen burayi duzenle. Her oyun icin [1. oyuncu, 2. oyuncu].
KEYMAPS = {"oc2": [OC2_A, OC2_B], "default": [GEN_A, OC2_B]}
MAX_KB_PLAYERS = 2


class FakeInput:
    def __init__(self):
        self.log = []

    def key(self, name, down): self.log.append(("key", name, down))
    def mouse_btn(self, which, down): self.log.append(("mouse", which, down))
    def mouse_move(self, dx, dy): self.log.append(("move", dx, dy))


class WinInput:
    def __init__(self):
        import ctypes
        from ctypes import wintypes

        ULONG_PTR = ctypes.c_size_t

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        self.ct, self.INPUT, self.KEYBDINPUT, self.MOUSEINPUT = ctypes, INPUT, KEYBDINPUT, MOUSEINPUT
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.send = user32.SendInput
        self.send.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
        self.send.restype = wintypes.UINT
        self.failures = 0
        self.last_error = 0

    def _go(self, inp):
        if self.send(1, self.ct.byref(inp), self.ct.sizeof(inp)) != 1:
            self.failures += 1
            self.last_error = self.ct.get_last_error()
            print(f"SendInput basarisiz (hata {self.last_error})")

    def key(self, name, down):
        sc, ext = SC[name]
        flags = 0x0008 | (0x0001 if ext else 0) | (0 if down else 0x0002)
        inp = self.INPUT(type=1)
        inp.u.ki = self.KEYBDINPUT(0, sc, flags, 0, 0)
        self._go(inp)

    def mouse_btn(self, which, down):
        flag = {("L", True): 0x2, ("L", False): 0x4, ("R", True): 0x8, ("R", False): 0x10}[(which, down)]
        inp = self.INPUT(type=0)
        inp.u.mi = self.MOUSEINPUT(0, 0, 0, flag, 0, 0)
        self._go(inp)

    def mouse_move(self, dx, dy):
        inp = self.INPUT(type=0)
        inp.u.mi = self.MOUSEINPUT(int(dx), int(dy), 0, 0x1, 0, 0)
        self._go(inp)


try:
    INPUT = FakeInput() if DRY or os.name != "nt" else WinInput()
except Exception as e:
    print(f"Klavye modu kullanilamiyor: {e}")
    INPUT = FakeInput()


def is_admin():
    """PadMate yonetici olarak mi calisiyor? (Windows disinda None)"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return None


def clamp(v, lo=-1.0, hi=1.0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    if v != v:  # NaN
        return 0.0
    return max(lo, min(hi, v))


# ---------------------------------------------------------------- oyuncular
class Player:
    def __init__(self, slot, client_id):
        self.slot = slot
        self.client_id = client_id
        self.color = COLORS[slot]
        self.pad = None
        self.held = set()          # gamepad'de basili tuslar
        self.keys_down = set()     # klavye/farede basili tuslar
        self.input = "pad"
        self.game = "full"
        self.ws = None
        self.left_at = None
        self.rtt = None
        self.rx = self.ry = 0.0
        self.ensure_pad()

    # --- mod degisimleri
    def ensure_pad(self):
        if self.pad is None:
            self.pad = FakePad() if DRY else vg.VX360Gamepad()

    def keymap(self):
        return KEYMAPS.get(self.game, KEYMAPS["default"])[self.slot]

    def set_input(self, mode):
        if mode not in ("pad", "kb") or mode == self.input:
            return
        if mode == "kb" and self.slot >= MAX_KB_PLAYERS:
            raise ValueError(f"Klavye modu en fazla {MAX_KB_PLAYERS} oyuncu icin var.")
        self.neutral()
        self.input = mode
        if mode == "kb":
            self.pad = None  # sanal gamepad'i cikar; oyun bu oyuncuyu klavyeden alacak
            import gc
            gc.collect()  # nesne hemen silinsin ki gamepad oyundan da kalksin
        else:
            self.ensure_pad()

    def set_game(self, game):
        if isinstance(game, str) and game != self.game:
            self.release_keys()
            self.game = game[:20]

    # --- girdi
    def apply(self, s):
        if not isinstance(s, dict):
            return
        b = s.get("b")
        b = {n for n in b if isinstance(n, str)} if isinstance(b, list) else set()
        if self.input == "kb":
            self._apply_kb(s, b)
        else:
            self._apply_pad(s, b)

    def _apply_pad(self, s, b):
        pad = self.pad
        if pad is None:
            return
        pad.left_joystick_float(x_value_float=clamp(s.get("lx")), y_value_float=clamp(s.get("ly")))
        pad.right_joystick_float(x_value_float=clamp(s.get("rx")), y_value_float=clamp(s.get("ry")))
        pad.left_trigger_float(value_float=1.0 if "LT" in b else 0.0)
        pad.right_trigger_float(value_float=1.0 if "RT" in b else 0.0)
        want = {n for n in b if n in BTN}
        for n in want - self.held:
            pad.press_button(button=BTN[n])
        for n in self.held - want:
            pad.release_button(button=BTN[n])
        self.held = want
        pad.update()

    def _apply_kb(self, s, b):
        km = self.keymap()
        lx, ly = clamp(s.get("lx")), clamp(s.get("ly"))
        dirs = set()
        if ly > 0.45: dirs.add("UP")
        if ly < -0.45: dirs.add("DOWN")
        if lx < -0.45: dirs.add("LEFT")
        if lx > 0.45: dirs.add("RIGHT")
        want = set()
        for name in dirs | b:
            k = km.get(name)
            if isinstance(k, str):
                want.add(k)
        for k in sorted(want - self.keys_down):
            self._press(k, True)
        for k in sorted(self.keys_down - want):
            self._press(k, False)
        self.keys_down = want
        if km.get("mouse"):
            self.rx, self.ry = clamp(s.get("rx")), clamp(s.get("ry"))

    @staticmethod
    def _press(k, down):
        if k.startswith("MOUSE_"):
            INPUT.mouse_btn(k[6:], down)
        elif k in SC:
            INPUT.key(k, down)

    def release_keys(self):
        for k in sorted(self.keys_down):
            self._press(k, False)
        self.keys_down = set()
        self.rx = self.ry = 0.0

    def neutral(self):
        self.release_keys()
        if self.pad is not None:
            self._apply_pad({}, set())

    def close(self):
        self.neutral()
        self.pad = None  # nesne silinince sanal gamepad cikarilir

    def info(self):
        return {"n": self.slot + 1, "color": self.color, "connected": self.ws is not None,
                "input": self.input, "game": self.game, "rtt": self.rtt}


players: dict[int, Player] = {}


def assign_slot(client_id):
    """Ayni telefon geri gelirse ayni oyuncu numarasini alir."""
    for p in players.values():
        if client_id and p.client_id == client_id:
            return p, True
    free = [i for i in range(MAX_PLAYERS) if i not in players]
    if not free:
        gone = [p for p in players.values() if p.ws is None]
        if not gone:
            return None, False
        oldest = min(gone, key=lambda p: p.left_at or 0)
        oldest.close()
        players.pop(oldest.slot, None)
        free = [oldest.slot]
    p = Player(free[0], client_id)
    players[p.slot] = p
    return p, False


def schedule_cleanup(p):
    stamp = p.left_at

    def cleanup():
        if players.get(p.slot) is p and p.ws is None and p.left_at == stamp:
            p.close()
            players.pop(p.slot, None)
            print(f"Oyuncu {p.slot + 1} kaldirildi (geri donmedi)")

    asyncio.get_running_loop().call_later(GRACE, cleanup)


async def mouse_loop(app):
    async def run():
        while True:
            for p in list(players.values()):
                if p.input == "kb" and (abs(p.rx) > 0.08 or abs(p.ry) > 0.08):
                    curve = lambda v: (abs(v) ** 1.6) * (1 if v > 0 else -1)
                    INPUT.mouse_move(curve(p.rx) * 16, -curve(p.ry) * 16)
            await asyncio.sleep(0.01)

    task = asyncio.create_task(run())
    yield
    task.cancel()


# ---------------------------------------------------------------- ag / adresler
def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))  # paket gonderilmez, sadece rota secilir
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


HTTPS_OK = False


def phone_url(secure=False, host=None):
    host = host or lan_ip()
    if secure:
        return f"https://{host}:{HTTPS_PORT}/?k={TOKEN}"
    return f"http://{host}:{PORT}/?k={TOKEN}"


def mdns_host():
    return socket.gethostname().split(".")[0].lower() + ".local"


def ensure_cert():
    """Gyro ve sallama icin tarayicilar guvenli baglanti ister: kendinden imzali sertifika."""
    cert, key = DATA / "cert.pem", DATA / "key.pem"
    if cert.exists() and key.exists():
        return cert, key
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, APP_NAME)])
    san = [x509.DNSName(mdns_host()), x509.DNSName("localhost")]
    try:
        san.append(x509.IPAddress(ipaddress.ip_address(lan_ip())))
    except ValueError:
        pass
    now = datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=3650))
         .add_extension(x509.SubjectAlternativeName(san), critical=False).sign(k, hashes.SHA256()))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                    serialization.NoEncryption()))
    cert.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    return cert, key


def local_only(handler):
    async def wrapper(request):
        if request.remote not in ("127.0.0.1", "::1"):
            raise web.HTTPForbidden(text="Sadece bu bilgisayardan acilabilir.")
        return await handler(request)

    return wrapper


# ---------------------------------------------------------------- sayfalar
async def controller(request):
    return web.FileResponse(RES / "controller.html", headers={"Cache-Control": "no-cache"})


HOST_HTML = """<!doctype html><html lang="tr"><meta charset="utf-8"><title>PadMate</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,sans-serif;color:#eef1fb;min-height:100vh;
background:radial-gradient(900px 500px at 20% 0%,rgba(108,140,255,.25),transparent),radial-gradient(900px 500px at 90% 100%,rgba(255,77,210,.18),transparent),#070912;
display:flex;align-items:center;justify-content:center;padding:30px}
.wrap{display:grid;grid-template-columns:auto 1fr;gap:40px;align-items:center;max-width:1000px;width:100%}
h1{margin:0 0 6px;font-size:34px}p{color:#aab5d6;margin:6px 0}
.qr{background:#fff;padding:16px;border-radius:22px;box-shadow:0 20px 60px rgba(0,0,0,.5)}.qr img{width:300px;display:block}
code{background:rgba(255,255,255,.08);padding:4px 8px;border-radius:8px;font-size:13px;user-select:all}
.slots{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:22px 0}
.s{border-radius:18px;padding:16px 18px;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.08)}
.s b{display:flex;align-items:center;gap:10px;font-size:18px}.s i{width:14px;height:14px;border-radius:50%;background:#444;display:inline-block}
.s small{display:block;color:#8d98bb;margin-top:6px;font-size:13px}
.s.on{border-color:var(--c);box-shadow:0 0 30px color-mix(in srgb,var(--c) 30%,transparent)}.s.on i{background:var(--c);box-shadow:0 0 12px var(--c)}
.s.wait{border-color:color-mix(in srgb,var(--c) 40%,transparent);opacity:.7}
.tabs{display:flex;gap:8px;margin-top:14px}.tabs a{color:#cdd6f4;font-size:13px;padding:6px 12px;border:1px solid rgba(255,255,255,.15);border-radius:20px;cursor:pointer;text-decoration:none}
.tabs a.sel{background:#6c8cff;border-color:#6c8cff;color:#fff}
.tip{font-size:13px;color:#8d98bb;line-height:1.5}
</style>
<div class="wrap">
 <div><div class="qr"><img id="qr" src="/qr.svg"></div>
  <div class="tabs"><a id="t0" class="sel" onclick="sw(0)">Normal</a><a id="t1" onclick="sw(1)">Gyro / Sallama (güvenli)</a></div></div>
 <div>
  <h1>PadMate</h1>
  <p>Telefon kamerasıyla QR'ı okut. Misafirler de uygulama indirmeden aynı QR ile katılır.</p>
  <p><code id="url">__URL__</code></p>
  <p>PadMate iPhone uygulamasında elle bağlanmak için: Adres <code>__IP__</code> · Kod <code>__KEY__</code></p>
  <div class="slots" id="sl"></div>
  <div class="tip">QR'sız bağlanmak için: telefonda sayfa açıkken Paylaş → <b>Ana Ekrana Ekle</b>. Sonraki seferlerde ikona dokunman yeterli.<br>
  IP değişirse şu adres de çalışır: <code>__MDNS__</code><br>
  Güvenli sekmesinde telefon bir kez "güvenli değil" uyarısı gösterir; "Yine de devam et" ile geç (sertifika bu PC'nin kendisi).</div>
 </div>
</div>
<script>
const U=["__URL__","__SURL__"],HS=__HTTPS__;
function sw(i){if(i&&!HS){alert('Güvenli bağlantı için cryptography paketi gerekli.');return}
document.getElementById('qr').src='/qr.svg'+(i?'?secure=1':'');document.getElementById('url').textContent=U[i];
document.getElementById('t0').className=i?'':'sel';document.getElementById('t1').className=i?'sel':'';}
const GN={full:'Tam Gamepad',oc2:'Overcooked 2',itt:'It Takes Two',pummel:'Pummel Party'};
const C=["#4c8dff","#ff5a52","#3ccf6e","#ffc83a"];
async function t(){try{const r=await (await fetch('/status')).json();const by={};r.players.forEach(p=>by[p.n]=p);
document.getElementById('sl').innerHTML=[1,2,3,4].map(n=>{const p=by[n];
const st=!p?'Boş':p.connected?((p.input==='kb'?'Klavye':'Gamepad')+' · '+(GN[p.game]||p.game)+(p.rtt!=null?' · '+p.rtt+' ms':'')):'Yeniden bağlanması bekleniyor…';
return `<div class="s ${p?(p.connected?'on':'wait'):''}" style="--c:${C[n-1]}"><b><i></i>Oyuncu ${n}</b><small>${st}</small></div>`}).join('')}catch(e){}}
t();setInterval(t,1000);
</script></html>"""


@local_only
async def host_page(request):
    html = (HOST_HTML.replace("__URL__", phone_url()).replace("__SURL__", phone_url(True))
            .replace("__MDNS__", phone_url(host=mdns_host())).replace("__HTTPS__", "true" if HTTPS_OK else "false")
            .replace("__IP__", lan_ip()).replace("__KEY__", TOKEN))
    return web.Response(text=html, content_type="text/html")


@local_only
async def qr_svg(request):
    img = qrcode.make(phone_url(secure=request.query.get("secure") == "1"), image_factory=qrcode.image.svg.SvgPathImage)
    buf = BytesIO()
    img.save(buf)
    return web.Response(body=buf.getvalue(), content_type="image/svg+xml")


@local_only
async def status(request):
    return web.json_response({"players": [p.info() for _, p in sorted(players.items())]})


def launch_game(game):
    appid = STEAM_GAMES.get(game)
    if not appid:
        return False
    url = f"steam://rungameid/{appid}"
    if os.name == "nt" and not DRY:
        os.startfile(url)
    else:
        print(f"[TEST] Baslatilacakti: {url}")
    return True


async def ws_handler(request):
    if request.query.get("k") != TOKEN:
        raise web.HTTPForbidden(text="Gecersiz anahtar. PC'deki QR'i tekrar okut.")
    ws = web.WebSocketResponse(heartbeat=10)
    await ws.prepare(request)
    player = None
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                d = json.loads(msg.data)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            t = d.get("t", "s")

            if player is None:
                cid = d.get("id") if isinstance(d.get("id"), str) else None
                try:
                    player, back = assign_slot(cid[:64] if cid else None)
                except Exception as e:
                    await ws.send_json({"t": "error", "msg": f"Sanal gamepad olusturulamadi (ViGEmBus kurulu mu?): {e}"})
                    break
                if player is None:
                    await ws.send_json({"t": "error", "msg": "Oda dolu (en fazla 4 oyuncu)."})
                    break
                if player.ws is not None and player.ws is not ws:
                    await player.ws.close()  # ayni telefonun eski baglantisi
                player.ws, player.left_at = ws, None
                print(f"Oyuncu {player.slot + 1} {'geri dondu' if back else 'baglandi'} ({request.remote})")
                await ws.send_json({"t": "welcome", "player": player.slot + 1, "color": player.color,
                                    "https": HTTPS_PORT if HTTPS_OK else None, "token": TOKEN})
                if t == "hello":
                    t = "cfg"  # hello de oyun/giris bilgisini tasir

            if t == "s":
                player.apply(d)
            elif t == "cfg":
                player.set_game(d.get("game"))
                was = player.input
                try:
                    player.set_input(d.get("input", player.input))
                    if player.input == "kb" and was != "kb":
                        tip = "Klavye modu açık: tuşlar PC'de önde olan pencereye gider, oyun penceresine bir kez tıkla."
                        if is_admin() is False:
                            tip += " Tepki yoksa PadMate'i yönetici olarak başlat (saatin yanındaki ikon)."
                        await ws.send_json({"t": "toast", "msg": tip})
                except ValueError as e:
                    await ws.send_json({"t": "warn", "msg": str(e), "input": player.input})
                except Exception as e:
                    await ws.send_json({"t": "warn", "msg": f"Gamepad olusturulamadi: {e}", "input": player.input})
            elif t == "ping":
                r = d.get("rtt")
                player.rtt = int(r) if isinstance(r, (int, float)) and 0 <= r < 10000 else player.rtt
                await ws.send_json({"t": "pong", "ts": d.get("ts")})
            elif t == "launch":
                ok = launch_game(d.get("game"))
                await ws.send_json({"t": "toast", "msg": "PC'de oyun açılıyor…" if ok else "Bu oyun için Steam kısayolu yok."})
    finally:
        if player is not None and player.ws is ws:
            player.neutral()  # tuslar takili kalmasin; gamepad takili kalir ki oyun oyuncuyu dusurmesin
            player.ws, player.left_at = None, time.monotonic()
            schedule_cleanup(player)
            print(f"Oyuncu {player.slot + 1} koptu, {int(GRACE)} sn yeri saklaniyor")
    return ws


def make_app():
    app = web.Application()
    app.add_routes([
        web.get("/", controller), web.get("/host", host_page), web.get("/qr.svg", qr_svg),
        web.get("/status", status), web.get("/ws", ws_handler),
    ])
    app.cleanup_ctx.append(mouse_loop)
    return app


async def serve(stop: asyncio.Event | None = None):
    global HTTPS_OK
    runner = web.AppRunner(make_app())
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    try:
        cert, key = ensure_cert()
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(cert, key)
        await web.TCPSite(runner, "0.0.0.0", HTTPS_PORT, ssl_context=ctx).start()
        HTTPS_OK = True
    except Exception as e:
        print(f"Guvenli baglanti (gyro/sallama) kapali: {e}")
    print("=" * 60)
    print(" PADMATE")
    print(f" Telefonda ac      : {phone_url()}")
    if HTTPS_OK:
        print(f" Gyro/sallama icin : {phone_url(True)}")
    print(f" PC'de QR sayfasi  : http://localhost:{PORT}/host")
    print("=" * 60)
    try:
        await (stop or asyncio.Event()).wait()
    finally:
        for p in list(players.values()):
            p.close()
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass
