"""Einstieg der Windows-exe (PyInstaller, Workflow kartendaten.yml).

    Kartenscanner.exe            Kartenscanner: Handy fotografiert, PC erkennt, Prüfen und Übernehmen am PC (#70)
    Kartenscanner.exe ORDNER     nur die Trefferquote der Fotos im Ordner messen (#69)
"""
import sys

from scanner import app, measure

if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    sys.exit(measure.main(sys.argv[1:]) if args else app.main(sys.argv[1:]))
