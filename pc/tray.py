"""PadMate - sistem tepsisi surumu: siyah pencere yok, saatin yaninda ikon olarak calisir."""
import asyncio
import os
import threading
import webbrowser
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

import server

HOST_URL = f"http://localhost:{server.PORT}/host"


def make_icon():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 16, 60, 50), radius=16, fill=(108, 140, 255, 255))
    d.ellipse((12, 26, 24, 38), fill=(255, 255, 255, 230))       # cubuk
    for x, y, c in ((44, 24, (60, 207, 110)), (50, 31, (255, 90, 82)), (38, 31, (76, 141, 255)), (44, 37, (255, 200, 58))):
        d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=c + (255,))  # ABXY
    return img


def check_driver():
    """Sanal gamepad surucusu (ViGEmBus) yoksa kurmayi teklif et."""
    if os.name != "nt" or server.DRY:
        return
    try:
        server.vg.VX360Gamepad()  # olusup hemen silinir
        return
    except Exception:
        pass
    import ctypes

    msi = Path(server.vg.__file__).parent / "win" / "vigem" / "install" / "x64" / "ViGEmBusSetup_x64.msi"
    text = ("PadMate'in telefonları gamepad olarak gösterebilmesi için ücretsiz ViGEmBus sürücüsü gerekiyor.\n\n"
            "Şimdi kurulsun mu? (Kurulumdan sonra PadMate'i yeniden başlat.)")
    # 4 = Evet/Hayir, 0x40 = bilgi ikonu
    if ctypes.windll.user32.MessageBoxW(None, text, "PadMate", 0x4 | 0x40) == 6:
        if msi.exists():
            os.startfile(str(msi))
        else:
            webbrowser.open("https://github.com/nefarius/ViGEmBus/releases/latest")


def run_server():
    asyncio.run(server.serve())


def main():
    threading.Thread(target=check_driver, daemon=True).start()
    threading.Thread(target=run_server, daemon=True).start()

    def open_host(icon=None, item=None):
        webbrowser.open(HOST_URL)

    def quit_app(icon, item):
        icon.stop()
        os._exit(0)  # sanal gamepad'ler surec bitince kaldirilir

    def restart_admin(icon, item):
        import ctypes, sys
        exe = sys.executable
        params = "" if getattr(sys, "frozen", False) else f'"{os.path.abspath(__file__)}"'
        if ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1) > 32:
            icon.stop()
            os._exit(0)

    icon = pystray.Icon(
        "PadMate", make_icon(), "PadMate",
        menu=pystray.Menu(
            pystray.MenuItem("QR sayfasını aç", open_host, default=True),
            pystray.MenuItem("Yönetici olarak yeniden başlat (klavye modu için)", restart_admin,
                             visible=lambda item: server.is_admin() is False),
            pystray.MenuItem("Çıkış", quit_app),
        ),
    )
    threading.Timer(1.5, open_host).start()
    icon.run()


if __name__ == "__main__":
    main()
