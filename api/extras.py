"""
Extras: the home page notice board, the printable sign with QR codes, and saved
map pins.
"""
import json
import os
import re
import shutil
import socket
import threading
import time

from config import PINS, load_settings, save_settings
from system import run

def get_notice():
    n = load_settings().get("notice") or {}
    return {"text": n.get("text", ""), "updated": n.get("updated")}


def set_notice(text):
    text = str(text or "").strip()[:2000]
    save_settings(notice={"text": text, "updated": time.time() if text else None})


def whereami():
    """This Pi's name and addresses, so the home page can say how to reach it."""
    r = run(["hostname", "-I"], timeout=5)
    ips = [ip for ip in r.stdout.split() if "." in ip]          # IPv4 addresses, the easy ones to type
    name = socket.gethostname()
    return {"name": name, "local": f"http://{name}.local", "ips": [f"http://{ip}" for ip in ips]}


def get_wifi():
    w = load_settings().get("wifi") or {}
    return {"ssid": w.get("ssid", "CODEX"), "password": w.get("password", ""), "address": w.get("address", f"http://{socket.gethostname()}.local"),
            "qrencode": bool(shutil.which("qrencode"))}


def set_wifi(body):
    ssid = str(body.get("ssid") or "").strip()[:32]
    if not ssid:
        raise ValueError("Enter the Wi-Fi name.")
    address = str(body.get("address") or f"http://{socket.gethostname()}.local").strip()[:100]
    if not re.match(r"https?://[\w.\-:/]+$", address):
        raise ValueError("The address should look like http://codex.local")
    save_settings(wifi={"ssid": ssid, "password": str(body.get("password") or "")[:63], "address": address})


def qr_svg(text):
    """A QR code as SVG, made by the small qrencode program (sudo apt install qrencode)."""
    r = run(["qrencode", "-t", "SVG", "-l", "M", "-m", "2", "--rle", "-o", "-", text], timeout=10)
    if r.returncode != 0 or "<svg" not in r.stdout:
        return None
    return r.stdout[r.stdout.index("<svg"):]


def sign_page():
    import html as H
    w = get_wifi()
    esc = lambda v: re.sub(r'([\\;,:"])', r"\\\1", v)
    wifi = (f"WIFI:T:WPA;S:{esc(w['ssid'])};P:{esc(w['password'])};;" if w["password"]
            else f"WIFI:T:nopass;S:{esc(w['ssid'])};;")
    q1, q2 = qr_svg(wifi), qr_svg(w["address"])
    if not (q1 and q2):
        return ("<!doctype html><meta charset=utf-8><body style='font:18px system-ui;padding:30px'>"
                "<h1>QR codes need one small program</h1><p>On the Pi, run:</p>"
                "<pre>sudo apt install -y qrencode</pre><p>then reload this page.</p>")
    pw = (f"Password: <b>{H.escape(w['password'])}</b>" if w["password"] else "No password")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>CODEX sign</title>
<style>
  body {{ font: 18px/1.4 system-ui, sans-serif; color: #111; background: #fff; margin: 0; }}
  .page {{ max-width: 760px; margin: 0 auto; padding: 28px; text-align: center; }}
  h1 {{ font-size: 54px; margin: 0; letter-spacing: .04em; }}
  .sub {{ font-size: 20px; color: #444; margin: 4px 0 26px; }}
  .steps {{ display: grid; grid-template-columns: 1fr 1fr; gap: 26px; }}
  .step {{ border: 3px solid #111; border-radius: 18px; padding: 18px; }}
  .n {{ display: inline-block; width: 40px; height: 40px; line-height: 40px; border-radius: 50%; background: #111;
       color: #fff; font-weight: 700; font-size: 22px; }}
  .step h2 {{ font-size: 24px; margin: 10px 0 6px; }}
  .step svg {{ width: 100%; max-width: 260px; height: auto; display: block; margin: 8px auto; }}
  .small {{ font-size: 15px; color: #333; }}
  .foot {{ margin-top: 24px; font-size: 15px; color: #444; }}
  .print {{ margin: 18px auto 0; font: 600 16px system-ui; padding: 10px 20px; border-radius: 999px; border: 0;
           background: #f5923e; cursor: pointer; }}
  @media print {{ .print {{ display: none; }} .page {{ padding: 0; }} }}
  @media (max-width: 600px) {{ .steps {{ grid-template-columns: 1fr; }} h1 {{ font-size: 40px; }} }}
</style></head><body><div class="page">
  <h1>CODEX</h1>
  <div class="sub">Free offline library: reference, medical guides, maps and files. No internet needed.</div>
  <div class="steps">
    <div class="step"><span class="n">1</span><h2>Join the Wi-Fi</h2>{q1}
      <div>Network: <b>{H.escape(w['ssid'])}</b><br>{pw}</div></div>
    <div class="step"><span class="n">2</span><h2>Open CODEX</h2>{q2}
      <div><b>{H.escape(w['address'])}</b></div>
      <div class="small">If your phone says the network has no internet, choose to stay connected.</div></div>
  </div>
  <div class="foot">Scan with your phone's camera.</div>
  <button class="print" onclick="print()">Print this sign</button>
</div></body></html>"""


pins_lock = threading.Lock()


def load_pins():
    try:
        with open(PINS) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save_pin(body):
    """Add a pin, or change one (same id). Name and note are plain text."""
    try:
        lat, lon = float(body.get("lat")), float(body.get("lon"))
    except (TypeError, ValueError):
        raise ValueError("A pin needs a position.")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("That position isn't on Earth.")
    name = str(body.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Give the pin a name.")
    pin = {"id": str(body.get("id") or "") or os.urandom(5).hex(), "name": name,
           "note": str(body.get("note") or "").strip()[:500], "lat": round(lat, 6), "lon": round(lon, 6),
           "updated": time.time()}
    with pins_lock:
        pins = [p for p in load_pins() if p["id"] != pin["id"]] + [pin]
        if len(pins) > 2000:
            raise ValueError("That's a lot of pins. Delete some first.")
        with open(PINS + ".tmp", "w") as f:
            json.dump(pins, f)
        os.replace(PINS + ".tmp", PINS)


def delete_pin(pid):
    with pins_lock:
        pins = [p for p in load_pins() if p["id"] != pid]
        with open(PINS + ".tmp", "w") as f:
            json.dump(pins, f)
        os.replace(PINS + ".tmp", PINS)
