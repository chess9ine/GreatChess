"""Minimal chess: play against bots in a frosted-glass pygame window.

Run:  python main.py
"""
import multiprocessing


def main():
    from ui import App
    App().run()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
