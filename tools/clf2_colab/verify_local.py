#!/usr/bin/env python3
"""Reproducible local verification and seeded synthetic calibration CLI demo."""
import ast
import csv
import hashlib
import importlib.abc
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]


class NoTorch(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'torch' or fullname.startswith('torch.'):
            raise AssertionError('Local verification must not import torch')
        return None


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    sys.meta_path.insert(0, NoTorch())
    import colab_utils
    import calibrate
    assert 'torch' not in sys.modules
    sources = [Path('/tmp/opencode/clf2/A') / name for name in
               ('train_colab.py', 'classifier2_colab_A.ipynb', 'README.md', 'report.md')]
    sources += [Path('/tmp/opencode/clf2/compare/verdict.md'),
                REPO / 'onnx224_retrain/export_onnx.py',
                REPO / 'docs/superpowers/specs/2026-11-27-classifier2-8head-colab-design.md',
                REPO / 'pipe_7_trigger/verdict.py', REPO / 'pi_reference/5_verdict/verdict.py']
    metadata = sorted((REPO / 'onnx224_retrain/model').glob('*.json'))
    sources += metadata
    hashes = {str(path): sha256(path) for path in sources}
    manifest_path = ROOT / 'source_sha256.json'
    if manifest_path.exists():
        assert json.loads(manifest_path.read_text()) == hashes, 'Read-only source changed'
    else:
        manifest_path.write_text(json.dumps(hashes, indent=2), encoding='utf-8')
    print(f'Read-only source hashes: {len(hashes)}/{len(hashes)} unchanged', flush=True)

    tree = ast.parse((ROOT / 'train_colab.py').read_text())
    classes = next(ast.literal_eval(node.value) for node in tree.body
                   if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'CLASSES'
                                                          for t in node.targets))
    assert len(metadata) == len(classes) == 8
    for file in metadata:
        data = json.loads(file.read_text())
        assert classes[data['head']] == data['classes'], file
        assert {c: i for i, c in enumerate(classes[data['head']])} == data['class_to_idx'], file
    print('Deployment classes/order/class_to_idx: 8/8 PASS', flush=True)

    notebook = json.loads((ROOT / 'classifier2_colab_A.ipynb').read_text())
    assert notebook['nbformat'] == 4
    assert len({c['id'] for c in notebook['cells']}) == len(notebook['cells'])
    code_cells = [c for c in notebook['cells'] if c['cell_type'] == 'code']
    for cell in code_cells:
        code = ''.join(cell['source'])
        if cell['id'] == 'install':
            assert code.startswith('%pip install ')
        else:
            compile(code, f'notebook:{cell["id"]}', 'exec')
    print(f'Notebook: {len(code_cells)}/{len(code_cells)} code cells structurally valid (pip magic excluded)', flush=True)

    # Store deterministic independent fit/selection/audit originals under the allowed output tree.
    demo = ROOT / 'demo'
    demo.mkdir(exist_ok=True)
    class_file = demo / 'classes.json'
    class_file.write_text(json.dumps(classes, indent=2), encoding='utf-8')
    rng = np.random.default_rng(20261127)
    header = ['head', 'true_label', 'origin_id', 'domain'] + [f'logit_{i}' for i in range(9)]
    work = 3 * len(classes)
    processed = 0
    for split in ('fit', 'selection', 'audit'):
        with (demo / f'{split}.csv').open('w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(header)
            for head, names in classes.items():
                n, k = 600, len(names)
                # Biased class priors + noisy logits, deliberately overconfident by factor 3.
                latent = rng.normal(0, 1.8, (n, k)) + np.linspace(-0.4, 0.4, k)
                p = np.exp(latent - latent.max(axis=1, keepdims=True))
                p /= p.sum(axis=1, keepdims=True)
                labels = (rng.random(n)[:, None] > p.cumsum(axis=1)).sum(axis=1)
                logits = latent * 3.
                for i in range(n):
                    writer.writerow([head, names[labels[i]], f'{split}:{head}:{i}',
                                     'base' if i % 2 == 0 else '307']
                                    + logits[i].tolist() + [''] * (9 - k))
                processed += 1
                print(f'demo generation {processed}/{work} ({processed / work:.1%})', flush=True)
    subprocess.run([sys.executable, str(ROOT / 'calibrate.py'), '--logits', str(demo / 'fit.csv'),
                    '--threshold-logits', str(demo / 'selection.csv'),
                    '--audit-logits', str(demo / 'audit.csv'), '--classes', str(class_file),
                    '--preprocessing', 'SYNTHETIC seeded NumPy logits; no image preprocessing',
                    '--out', str(demo)], check=True)
    temperatures = json.loads((demo / 'temperature.json').read_text())['heads']
    report = json.loads((demo / 'calibration_report.json').read_text())
    with (demo / 'threshold_sweep.csv').open(newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 8 * 101
    fit = calibrate.read_logits(demo / 'fit.csv', classes)
    for head, record in temperatures.items():
        temperature = record['T']
        assert math.isfinite(temperature) and temperature > 0
        z = fit[head]['z']
        assert np.array_equal(z.argmax(1), (z / temperature).argmax(1))
        assert record['argmax_preserved']
        before, after = report['heads'][head]['fit']['before'], report['heads'][head]['fit']['after']
        assert after['nll'] <= before['nll'] + 1e-12
        assert sum(b['count'] for b in after['bins']) == 600
        print(f'DEMO {head}: T={temperature:.10f} NLL={before["nll"]:.6f}->{after["nll"]:.6f} argmax PASS')
    assert 'torch' not in sys.modules
    assert {str(path): sha256(path) for path in sources} == hashes
    results = {'status': 'PASS', 'class_heads': 8, 'notebook_code_cells': len(code_cells),
               'demo_rows_per_split': 4800, 'sweep_rows': len(rows),
               'temperatures': {h: r['T'] for h, r in temperatures.items()},
               'positive_finite_T': True, 'argmax_preserved': True,
               'torch_imported': False, 'sources_unchanged': True}
    (ROOT / 'verification_results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    print('Local verification PASS; results: tools/clf2_colab/verification_results.json', flush=True)


if __name__ == '__main__':
    main()
