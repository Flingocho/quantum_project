import time
from pathlib import Path
from playwright.sync_api import sync_playwright
D = Path(__file__).parent
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(device_scale_factor=2)
    pg.goto((D / "logo.html").as_uri()); pg.wait_for_load_state("networkidle"); time.sleep(1)
    pg.evaluate("document.fonts.ready")
    pg.locator("#mark").screenshot(path=str(D / "quantum_trust_icono.png"), omit_background=True)
    pg.locator("#h-dark").screenshot(path=str(D / "quantum_trust_logo_fondo_oscuro.png"), omit_background=True)
    pg.locator("#h-light").screenshot(path=str(D / "quantum_trust_logo_fondo_claro.png"), omit_background=True)
    # versión con fondo oscuro incluido, para usar tal cual
    pg.evaluate("document.getElementById('h-dark').classList.add('bg-dark')")
    pg.locator("#h-dark").screenshot(path=str(D / "quantum_trust_logo_oscuro_con_fondo.png"))
    b.close()
