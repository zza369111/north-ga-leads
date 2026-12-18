"""
Autonomous Mobile Device AI Controller
Provides direct AI perception and control over connected Android / mobile devices:
- Screen capture
- Touch, Swipe, Keyboard input
- App launching (TikTok, YouTube, Chrome, Instagram, Maps)
- AI visual decision loop
"""

import os
import sys
import time
import subprocess
import adbutils

class PhoneController:
    def __init__(self):
        self.adb = adbutils.AdbClient(host="127.0.0.1", port=5037)
        self.device = None
        self.connect()

    def connect(self):
        devices = self.adb.device_list()
        if not devices:
            print("[WARN] No Android device detected yet.")
            print("       -> Connect your phone via USB.")
            print("       -> Enable 'Developer Options' and 'USB Debugging' in Settings.")
            return False
        self.device = devices[0]
        print(f"[OK] Connected to Android device: {self.device.serial}")
        return True

    def screenshot(self, filename="phone_screen.png"):
        if not self.device:
            if not self.connect(): return None
        out_path = os.path.join(os.path.dirname(__file__), filename)
        pil_img = self.device.screenshot()
        pil_img.save(out_path)
        print(f"[SCREEN] Saved screenshot: {out_path} ({pil_img.size[0]}x{pil_img.size[1]})")
        return out_path

    def tap(self, x, y):
        if not self.device: return
        print(f"[ACTION] Tapping ({x}, {y})")
        self.device.shell(f"input tap {x} {y}")

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        if not self.device: return
        print(f"[ACTION] Swiping from ({x1}, {y1}) to ({x2}, {y2})")
        self.device.shell(f"input swipe {x1} {y1} {x2} {y2} {duration_ms}")

    def type_text(self, text):
        if not self.device: return
        print(f"[ACTION] Typing: '{text}'")
        # Replace spaces with %s for adb
        safe_text = text.replace(" ", "%s")
        self.device.shell(f"input text \"{safe_text}\"")

    def press_key(self, key_name):
        keys = {
            "HOME": 3,
            "BACK": 4,
            "ENTER": 66,
            "APP_SWITCH": 187
        }
        code = keys.get(key_name.upper(), 3)
        print(f"[ACTION] Pressing Key: {key_name} (code {code})")
        self.device.shell(f"input keyevent {code}")

    def open_app(self, package_name):
        print(f"[ACTION] Launching {package_name}...")
        self.device.shell(f"monkey -p {package_name} -c android.intent.category.LAUNCHER 1")

if __name__ == "__main__":
    controller = PhoneController()
    if controller.device:
        print("[SUCCESS] Phone ready for autonomous AI control.")
    else:
        print("[READY] Plug in your Android Blu Tracfone via USB with USB Debugging enabled to begin.")
