"""Exercise the portable vision model with an isolated, off-screen test window."""

import io
import os
import subprocess
import sys
import time
from threading import Event

from PIL import Image

from brain.desktop import local_runtime
from brain.live import grab, identify
from brain.live_session import LiveSession, LocalChat

FIXTURE = """
import win32gui as g, win32con as c, os, time
def paint(dc):
    g.FillRect(dc,(0,0,640,360),g.GetStockObject(c.WHITE_BRUSH))
    red=g.CreateSolidBrush(255)
    blue=g.CreateSolidBrush(0xff0000)
    prev=g.SelectObject(dc,red)
    g.Ellipse(dc,60,100,200,240)
    g.FillRect(dc,(400,100,540,240),blue)
    g.SelectObject(dc,prev)
    g.DeleteObject(red)
    g.DeleteObject(blue)
def handle(hwnd,msg,w,l):
    if msg==c.WM_PAINT:
        dc,ps=g.BeginPaint(hwnd)
        paint(dc)
        g.EndPaint(hwnd,ps)
        return 0
    if msg in (0x317,0x318):
        paint(w)
        return 0
    return g.DefWindowProc(hwnd,msg,w,l)
wc=g.WNDCLASS()
wc.lpszClassName="TestWindow"
wc.lpfnWndProc=handle
atom=g.RegisterClass(wc)
hwnd=g.CreateWindowEx(c.WS_EX_TOOLWINDOW|c.WS_EX_NOACTIVATE,atom,"Synthetic test fixture",c.WS_POPUP|c.WS_VISIBLE,30000,30000,640,360,0,0,0,None)
g.UpdateWindow(hwnd)
print(hwnd,os.getpid(),flush=True)
deadline=time.monotonic()+15
while g.IsWindow(hwnd) and time.monotonic()<deadline:
    g.PumpWaitingMessages()
    time.sleep(.01)
"""


def main():
    with subprocess.Popen(
        [sys.executable, "-c", FIXTURE], stdout=subprocess.PIPE, text=True
    ) as child:
        try:
            hwnd, pid = map(int, child.stdout.readline().split())
            window = identify(hwnd)
            if (
                not window
                or window.pid != pid
                or window.title != "Synthetic test fixture"
            ):
                raise RuntimeError("Failed to identify fixture")
            session = LiveSession()
            session.select(window)
            session.sample(identify, grab)
            _, frame = session.frames[-1]
            image = Image.open(io.BytesIO(frame))
            print("Captured", image.size, flush=True)
            red, green, blue = image.convert("RGB").getpixel((130, 170))
            if red < 180 or green > 60 or blue > 60:
                raise RuntimeError("Failed to capture fixture colour")
        finally:
            if "window" in locals() and window and window.pid == pid:
                import win32gui

                win32gui.PostMessage(hwnd, 0x10, 0, 0)
            else:
                child.terminate()
    with local_runtime() as (port, models):
        os.environ["AI_TEACHER_OLLAMA_PORT"] = str(port)
        model = "qwen3-vl:2b"
        assert model in models
        chat = LocalChat(model)
        for n in range(2):
            start = time.monotonic()
            parts = chat.stream(
                "Name both coloured shapes from left to right. Only give their colours and shape names.",
                [],
                frame,
                Event(),
            )
            result = ""
            first = None
            for part in parts:
                if part.strip() and first is None:
                    first = round(time.monotonic() - start, 2)
                result += part
            print("Turn", n + 1, "first text", first, "s", ascii(result), flush=True)
            assert all(t in result.lower() for t in ("red", "circle", "blue", "square"))


if __name__ == "__main__":
    main()
