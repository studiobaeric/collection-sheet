"""DINOv2 von Hugging Face als ONNX-Datei speichern (läuft nur auf GitHub, Workflow kartendaten.yml).

    python -m scanner.export_model ZIEL.onnx [facebook/dinov2-base]

Kartenscanner und Datenbank-Bau rechnen danach mit ONNX Runtime, ohne torch. Die Datei nimmt jede Stapelgröße und
jede Bildgröße. Nach dem Speichern prüft das Skript, dass sie für beide Ansichten (ganze Karte, Motiv) dasselbe liefert
wie torch.
"""
import sys

import numpy as np

from . import vision

MAX_DIFF = 1e-3  # gemessen: etwa 5e-6


def _pooled(model):
    """Modell -> nur der Bildvektor (pooler_output), wie vision.Dino ihn liefert"""
    import torch

    class Pooled(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.model = model

        def forward(self, pixel_values):
            return self.model(pixel_values=pixel_values).pooler_output
    return Pooled().eval()


def export(model, path):
    import torch
    x = torch.zeros(2, 3, vision.FULL_SIZE[1], vision.FULL_SIZE[0])
    dyn = torch.export.Dim.DYNAMIC
    torch.onnx.export(_pooled(model), (x,), path, dynamo=True, input_names=['pixel_values'], output_names=['vector'],
                      dynamic_shapes=({0: dyn, 2: dyn, 3: dyn},), external_data=False)


def check(model, path):
    """Größte Abweichung zwischen torch und ONNX über beide Ansichten; Fehler, wenn zu groß"""
    import torch
    session = vision.Dino(path).session
    pooled = _pooled(model)
    worst = 0.0
    for w, h in (vision.FULL_SIZE, vision.ART_SIZE):
        x = torch.randn(3, 3, h, w)
        with torch.inference_mode():
            want = pooled(x).numpy()
        got = session.run(None, {'pixel_values': x.numpy()})[0]
        worst = max(worst, float(np.abs(got - want).max()))
    if worst > MAX_DIFF:
        raise RuntimeError('ONNX weicht von torch ab: %.2g' % worst)
    return worst


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    from transformers import AutoModel
    model = AutoModel.from_pretrained(argv[1] if len(argv) > 1 else 'facebook/dinov2-base').eval()
    export(model, argv[0])
    print('%s gespeichert, größte Abweichung zu torch: %.2g' % (argv[0], check(model, argv[0])))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
