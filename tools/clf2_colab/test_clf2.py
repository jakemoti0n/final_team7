"""CPU/NumPy-only regression tests; all scratch output stays in this directory."""
import importlib.util
import ast
import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PathsAndGate(unittest.TestCase):
    def test_glass_unsorted_remains_holdout_without_torch(self):
        # Execute the real data-preparation functions without importing training dependencies.
        helpers = load('colab_utils')
        tree = ast.parse((ROOT / 'train_colab.py').read_text())
        from collections import Counter
        import hashlib
        from types import SimpleNamespace
        namespace = {'Path': Path, 'Counter': Counter, 'hashlib': hashlib,
                     'json': json, 'math': math, 'digest': helpers.digest,
                     'resolve_head_dir': helpers.resolve_head_dir,
                     'tqdm': lambda rows, **kwargs: rows,
                     'EXTENSIONS': {'.jpg'}, 'CLASSES': {'glass_color_9class': ['a', 'b']}}
        functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                     and n.name in ('scan', 'prepare_data')]
        exec(compile(ast.Module(body=functions, type_ignores=[]), 'training-data-functions', 'exec'), namespace)
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            root = Path(tmp)
            for split in ('train', 'val'):
                for name in ('a', 'b'):
                    folder = root / 'base/glass_color' / split / name
                    folder.mkdir(parents=True)
                    (folder / '1.jpg').write_bytes(f'{split}:{name}'.encode())
            extra = root / 'supplement/glass_color/unsorted'
            extra.mkdir(parents=True)
            (extra / 'u.jpg').write_bytes(b'unlabeled glass')
            args = SimpleNamespace(data_root=root / 'base', supplement_root=root / 'supplement', seed=42)
            train, mixed, val, holdout, info = namespace['prepare_data'](args, 'glass_color_9class')
            self.assertEqual(len(train), 2)
            self.assertEqual(len(val), 2)
            self.assertEqual(mixed, [])
            self.assertEqual(holdout, [(extra / 'u.jpg', -1)])
            self.assertEqual(info['supplement_train'], 0)

    def test_glass_alias_base_and_supplement_and_canonical_priority(self):
        helpers = load('colab_utils')
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            root = Path(tmp)
            for source in ('base', 'supplement'):
                parent = root / source
                alias = parent / 'glass_color'
                alias.mkdir(parents=True)
                self.assertEqual(helpers.resolve_head_dir(parent, 'glass_color_9class'), alias)
                canonical = parent / 'glass_color_9class'
                canonical.mkdir()
                self.assertEqual(helpers.resolve_head_dir(parent, 'glass_color_9class'), canonical)
            with self.assertRaises(FileNotFoundError):
                helpers.resolve_head_dir(root, 'pet_state')

    def test_regression_tie_blocks_export_and_removes_stale_deployment(self):
        helpers = load('colab_utils')
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            out = Path(tmp)
            head = 'pet_state'
            raw = f'efficientnet_lite0_{head}.pth'
            (out / raw).write_bytes(b'raw checkpoint')
            for score in (0.79, 0.8):
                for name in helpers.deployment_names(head):
                    (out / name).write_text('stale')
                def forbidden():
                    self.fail('regressed/tied model must not export')
                status, report = helpers.finish_head(out, head, 0.8, score, 'sig', [raw], forbidden)
                self.assertEqual(status, 'regressed')
                self.assertFalse(report['ok'])
                self.assertEqual((out / raw).read_bytes(), b'raw checkpoint')
                self.assertTrue(all(not (out / n).exists() for n in helpers.deployment_names(head)))
                done = json.loads((out / 'completed.json').read_text())
                self.assertEqual(done['status'], 'regressed')
                self.assertIn(raw, done['artifacts'])

    def test_improvement_exports_identical_alias_and_hashes(self):
        helpers = load('colab_utils')
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            out = Path(tmp)
            head = 'pet_state'
            def export():
                helpers.write_metadata(out, head, {'classes': ['clean', 'dirty']})
                (out / f'efficientnet_lite0_{head}.onnx').write_bytes(b'onnx fixture')
                return {'ok': True}
            status, _ = helpers.finish_head(out, head, 0.8, 0.81, 'sig', [], export)
            self.assertEqual(status, 'completed')
            alias = (out / f'{head}.json').read_bytes()
            self.assertEqual(alias, (out / f'efficientnet_lite0_{head}.json').read_bytes())
            done = json.loads((out / 'completed.json').read_text())
            self.assertEqual(done['artifacts'][f'{head}.json'],
                             done['artifacts'][f'efficientnet_lite0_{head}.json'])


class Calibration(unittest.TestCase):
    def test_metrics_known_uniform_probabilities(self):
        c = load('calibrate')
        result = c.metrics(np.zeros((2, 2)), np.array([0, 1]), 1.)
        self.assertAlmostEqual(result['nll'], math.log(2))
        self.assertEqual(result['brier'], 0.5)
        self.assertEqual(result['ece_15'], 0.)
        self.assertEqual(result['accuracy'], 0.5)

    def test_bad_label_nonfinite_extra_logits_and_duplicate_origins_rejected(self):
        c = load('calibrate')
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            path = Path(tmp) / 'input.csv'
            header = 'head,true_label,origin_id,logit_0,logit_1,logit_2\n'
            for body in ('h,unsorted,x,1,0,\n', 'h,0,x,nan,0,\n', 'h,0,x,1,0,3\n',
                         'h,0,x,1,0,\nh,1,x,0,1,\n'):
                path.write_text(header + body)
                with self.assertRaises(ValueError):
                    c.read_logits(path, {'h': ['a', 'b']})

    def test_exact_bound_and_empty_acceptance(self):
        c = load('calibrate')
        self.assertAlmostEqual(c.binomial_upper(0, 59), 1 - 0.05 ** (1 / 59), places=12)
        self.assertGreater(c.binomial_upper(0, 58), 0.05)
        self.assertLess(c.binomial_upper(0, 59), 0.05)
        self.assertAlmostEqual(c.binomial_upper(1, 2), math.sqrt(0.95), places=10)
        self.assertEqual(c.binomial_upper(2, 2), 1.0)
        self.assertIsNone(c.binomial_upper(0, 0))

    def test_temperature_known_optimum_and_argmax(self):
        c = load('calibrate')
        # 80% correct, all logits have margin 4: optimal margin is log(4).
        z = np.tile([4., 0.], (100, 1))
        y = np.array([0] * 80 + [1] * 20)
        temperature, _ = c.fit_temperature(z, y)
        self.assertAlmostEqual(temperature, 4 / math.log(4), places=5)
        self.assertTrue(np.array_equal(z.argmax(1), (z / temperature).argmax(1)))
        self.assertLess(c.metrics(z, y, temperature)['nll'], c.metrics(z, y, 1)['nll'])
        self.assertEqual(sum(b['count'] for b in c.metrics(z, y, temperature)['bins']), 100)

    def test_sweep_inclusive_boundary_and_no_approval(self):
        c = load('calibrate')
        z = np.zeros((60, 2))
        y = np.zeros(60, dtype=int)
        rows, chosen = c.threshold_sweep(z, y, 1, ['a', 'b'])
        self.assertEqual(len(rows), 101)
        self.assertEqual(rows[50]['n_accept'], 60)
        self.assertEqual(rows[51]['n_accept'], 0)
        self.assertIsNone(rows[51]['selective_risk'])
        self.assertEqual(chosen['threshold'], 0.5)
        _, chosen = c.threshold_sweep(z[:58], y[:58], 1, ['a', 'b'])
        self.assertIsNone(chosen)


if __name__ == '__main__':
    unittest.main()
