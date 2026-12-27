"""Windowed entry for the portable Windows app."""

import ctypes
import sys
from tkinter import messagebox

from keys_midi.desktop import main

if sys.platform == "win32":
    ctypes.windll.user32.SetProcessDPIAware()
    ctypes.windll.kernel32.CreateMutexW.restype = ctypes.c_void_p
    ctypes.windll.user32.FindWindowW.restype = ctypes.c_void_p
    mutex = ctypes.windll.kernel32.CreateMutexW(
        None, False, "Local\\KeysCopilotMidiDesktop"
    )
    if ctypes.windll.kernel32.GetLastError() == 183:
        window = ctypes.windll.user32.FindWindowW(None, "Keys Copilot MIDI")
        if window:
            ctypes.windll.user32.ShowWindow(ctypes.c_void_p(window), 9)
            ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(window))
        else:
            messagebox.showinfo(
                "Keys Copilot MIDI", "Keys Copilot is already starting."
            )
        sys.exit(0)

main()
