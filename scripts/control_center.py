"""Windows desktop entry point."""
from tkinter import messagebox
import traceback

if __name__ == "__main__":
    try:
        from piharness.desktop import Center
        Center().mainloop()
    except Exception:
        messagebox.showerror("PiHarness", traceback.format_exc())
