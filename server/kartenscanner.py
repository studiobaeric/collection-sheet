"""Einstieg der Windows-exe (PyInstaller, Workflow kartendaten.yml): Trefferquote messen (#69)."""
import sys

from scanner import measure

if __name__ == '__main__':
    sys.exit(measure.main(sys.argv[1:]))
