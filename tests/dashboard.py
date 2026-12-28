"""Capture the actual desktop UI with fictional data on an isolated Xvfb display."""
from pathlib import Path
from unittest.mock import patch
import tkinter as tk
from PIL import ImageGrab
from commander import App
from tests.test_app import sample


def main():
    root = tk.Tk()
    with (patch.object(App, 'refresh'), patch.object(App, 'check_release'),
          patch.object(App, 'timer'), patch.object(App, 'poll'),
          patch('commander.record'), patch('commander.watch_ui')):
        app = App(root)
        gs, ps = sample()
        for gpu in gs:
            gpu.update(driver='nvidia', selectable=True)
        for instance in ps:
            instance.update(policy='no')
        app.apply_snapshot((gs, ps, 'Demo hardware and instances', True))
        app.status.config(text='Demo server    /    Local Docker    •    Sample data', fg='#42576a')
        root.geometry('1120x730+0+0')
        root.update()
        x, y = root.winfo_rootx(), root.winfo_rooty()
        Path('outputs').mkdir(exist_ok=True)
        ImageGrab.grab((x,y,x+root.winfo_width(),y+root.winfo_height()), xdisplay='').save('outputs/dashboard.png')
        app.finished.set()
        root.destroy()


if __name__ == '__main__':
    main()
