#!/usr/bin/env python3
"""NumPy-only per-head temperature fit and selective-risk threshold selection.

CSV: head,true_label,logit_0,...,logit_{C-1}; optional origin_id,domain.
For mixed class counts, unused trailing logit columns must be blank.
--logits fits T; --threshold-logits selects a threshold; --audit-logits audits it.
Without --threshold-logits, reuse fit data for an explicitly exploratory sweep.
"""
import argparse
import csv
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path

import numpy as np


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def load_classes(path):
    """Accept deployment JSON, directory of deployment JSONs, or {head: [classes]}."""
    files = sorted(path.glob('*.json')) if path.is_dir() else [path]
    classes = {}
    for file in files:
        data = json.loads(file.read_text(encoding='utf-8'))
        entries = {data['head']: data} if 'head' in data and 'classes' in data else data
        if not isinstance(entries, dict):
            raise ValueError(f'{file}: expected head-to-classes mapping or deployment metadata')
        for head, entry in entries.items():
            names = entry['classes'] if isinstance(entry, dict) else entry
            if (not isinstance(names, list) or len(names) < 2
                    or any(not isinstance(c, str) or not c for c in names)
                    or len(set(names)) != len(names)):
                raise ValueError(f'{file}: invalid class order for {head}')
            if isinstance(entry, dict) and 'class_to_idx' in entry:
                if entry['class_to_idx'] != {c: i for i, c in enumerate(names)}:
                    raise ValueError(f'{file}: class_to_idx mismatch')
            if head in classes and classes[head] != names:
                raise ValueError(f'{file}: conflicting class order for {head}')
            classes[head] = names
    if not classes:
        raise ValueError('No class metadata found')
    return classes, {str(file.resolve()): sha256(file) for file in files}


def read_logits(path, classes):
    grouped = {}
    with path.open(newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        if not {'head', 'true_label'}.issubset(reader.fieldnames or []):
            raise ValueError(f'{path}: missing head/true_label columns')
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(f'{path}: duplicate CSV columns')
        for line, row in enumerate(reader, 2):
            head = row['head']
            if head not in classes:
                raise ValueError(f'{path}:{line}: unknown head {head!r}')
            names = classes[head]
            label = row['true_label']
            if label in names:
                y = names.index(label)
            else:
                try:
                    y = int(label)
                except (ValueError, TypeError) as error:
                    raise ValueError(f'{path}:{line}: labeled data required; got {label!r}') from error
                if not 0 <= y < len(names):
                    raise ValueError(f'{path}:{line}: label out of range')
            try:
                z = [float(row[f'logit_{i}']) for i in range(len(names))]
            except (ValueError, TypeError, KeyError) as error:
                raise ValueError(f'{path}:{line}: missing/invalid logits') from error
            extras = [k for k, v in row.items() if k and k.startswith('logit_')
                      and k not in {f'logit_{i}' for i in range(len(names))} and v not in ('', None)]
            if extras or not np.isfinite(z).all():
                raise ValueError(f'{path}:{line}: wrong logit count or nonfinite logits')
            grouped.setdefault(head, []).append((z, y, row.get('origin_id', ''), row.get('domain', '') or 'unspecified'))
    if not grouped:
        raise ValueError(f'{path}: empty CSV')
    result = {}
    for head, rows in grouped.items():
        ids = [r[2] for r in rows]
        present = [i for i in ids if i]
        if len(set(present)) != len(present):
            raise ValueError(f'{path}: {head}: repeated origin_id; aggregate to independent originals first')
        result[head] = {'z': np.array([r[0] for r in rows], dtype=np.float64),
                        'y': np.array([r[1] for r in rows], dtype=int),
                        'origin_ids': ids, 'domains': np.array([r[3] for r in rows])}
    return result


def log_probabilities(z, temperature):
    if not math.isfinite(temperature) or temperature <= 0:
        raise ValueError('T must be finite and positive')
    shifted = (z - z.max(axis=1, keepdims=True)) / temperature
    return shifted - np.log(np.exp(shifted).sum(axis=1, keepdims=True))


def fit_temperature(z, y):
    """Golden-section minimization of unweighted NLL in s=log(T), [-10,10]."""
    def objective(s):
        return float(-log_probabilities(z, math.exp(s))[np.arange(len(y)), y].mean())
    lo, hi = -10., 10.
    ratio = (math.sqrt(5) - 1) / 2
    a, b = hi - ratio * (hi - lo), lo + ratio * (hi - lo)
    fa, fb = objective(a), objective(b)
    iterations = 0
    while hi - lo > 1e-8 and iterations < 160:
        if fa <= fb:
            hi, b, fb = b, a, fa
            a = hi - ratio * (hi - lo)
            fa = objective(a)
        else:
            lo, a, fa = a, b, fb
            b = lo + ratio * (hi - lo)
            fb = objective(b)
        iterations += 1
    # Include T=1 and endpoints: never return a worse NLL than the starting T.
    s = min([0., -10., 10., (lo + hi) / 2], key=objective)
    return math.exp(s), {'method': 'golden-section NLL', 's_bounds': [-10, 10],
                         'iterations': iterations, 's': s, 'boundary_fit': abs(s) > 9.99}


def metrics(z, y, temperature):
    lp = log_probabilities(z, temperature)
    p = np.exp(lp)
    q, pred = p.max(axis=1), p.argmax(axis=1)
    correct = pred == y
    onehot = np.eye(p.shape[1])[y]
    # [lo,hi), final bin includes confidence 1.0.
    indices = np.minimum((q * 15).astype(int), 14)
    bins, ece = [], 0.
    for i in range(15):
        mask = indices == i
        n = int(mask.sum())
        acc = float(correct[mask].mean()) if n else None
        confidence = float(q[mask].mean()) if n else None
        if n:
            ece += n / len(y) * abs(acc - confidence)
        bins.append({'lower': i / 15, 'upper': (i + 1) / 15, 'count': n,
                     'accuracy': acc, 'confidence': confidence})
    return {'n': len(y), 'nll': float(-lp[np.arange(len(y)), y].mean()),
            'brier': float(np.square(p - onehot).sum(axis=1).mean()),
            'ece_15': ece, 'accuracy': float(correct.mean()), 'bins': bins}


@lru_cache(maxsize=32768)
def binomial_upper(wrong, accepted):
    """One-sided 95% Clopper-Pearson bound; invert Binomial CDF, no SciPy."""
    if not 0 <= wrong <= accepted:
        raise ValueError('Invalid binomial counts')
    if accepted == 0:
        return None
    if wrong == accepted:
        return 1.
    if wrong == 0:
        return -math.expm1(math.log(0.05) / accepted)
    k = np.arange(wrong + 1, dtype=np.float64)
    # Stable log-CDF avoids factorial overflow and probability underflow.
    coefficients = np.array([math.lgamma(accepted + 1) - math.lgamma(int(i) + 1)
                             - math.lgamma(accepted - int(i) + 1) for i in k])
    lo, hi = wrong / accepted, 1.
    for _ in range(60):
        p = (lo + hi) / 2
        logcdf = float(np.logaddexp.reduce(coefficients + k * math.log(p)
                                          + (accepted - k) * math.log1p(-p)))
        if logcdf > math.log(0.05):
            lo = p
        else:
            hi = p
    return (lo + hi) / 2


def threshold_row(z, y, temperature, names, threshold):
    p = np.exp(log_probabilities(z, temperature))
    q, pred = p.max(axis=1), p.argmax(axis=1)
    accept = q >= threshold
    n, accepted = len(y), int(accept.sum())
    wrong = int(((pred != y) & accept).sum())
    upper = binomial_upper(wrong, accepted)
    by_class = {}
    for i, name in enumerate(names):
        mask = y == i
        count = int(mask.sum())
        selected = int((mask & accept).sum())
        correct = int((mask & accept & (pred == y)).sum())
        by_class[name] = {'n': count, 'n_accept': selected,
                          'acceptance_rate': selected / count if count else None,
                          'accepted_correct_recall': correct / count if count else None,
                          'hold_rate': 1 - selected / count if count else None}
    return {'threshold': threshold, 'n_total': n, 'n_accept': accepted,
            'n_wrong_accept': wrong, 'coverage': accepted / n,
            'selective_accuracy': 1 - wrong / accepted if accepted else None,
            'selective_risk': wrong / accepted if accepted else None,
            'wrong_accept_rate': wrong / n, 'hold_rate': 1 - accepted / n,
            'risk_upper_95': upper, 'gate': accepted > 0 and upper <= 0.05,
            'per_class': by_class}


def threshold_sweep(z, y, temperature, names):
    rows = [threshold_row(z, y, temperature, names, i / 100) for i in range(101)]
    candidates = [r for r in rows if r['gate']]
    selected = max(candidates, key=lambda r: (r['coverage'], -r['risk_upper_95'], r['threshold'])) if candidates else None
    return rows, selected


def describe(data, names, temperature):
    z, y = data['z'], data['y']
    return {'class_counts': {name: int((y == i).sum()) for i, name in enumerate(names)},
            'n_origins': len(set(i for i in data['origin_ids'] if i)),
            'origin_ids_complete': all(data['origin_ids']),
            'before': metrics(z, y, 1.), 'after': metrics(z, y, temperature),
            'domains': {str(domain): {'before': metrics(z[mask], y[mask], 1.),
                                       'after': metrics(z[mask], y[mask], temperature)}
                        for domain in sorted(set(data['domains']))
                        for mask in [data['domains'] == domain]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--logits', type=Path, required=True)
    parser.add_argument('--classes', type=Path, required=True)
    parser.add_argument('--threshold-logits', type=Path)
    parser.add_argument('--audit-logits', type=Path)
    parser.add_argument('--model-dir', type=Path, help='Optional raw ONNX directory for provenance hashes')
    parser.add_argument('--preprocessing', default='unspecified; must match deployed crop/RGB/resize/normalization')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    classes, class_hashes = load_classes(args.classes)
    fit = read_logits(args.logits, classes)
    selection = read_logits(args.threshold_logits, classes) if args.threshold_logits else fit
    audit = read_logits(args.audit_logits, classes) if args.audit_logits else None
    for group in (selection, audit):
        if group is not None and set(group) != set(fit):
            parser.error('fit, selection and audit must contain the same heads')
    split_paths = [p.resolve() for p in (args.logits, args.threshold_logits, args.audit_logits) if p]
    if len(set(split_paths)) != len(split_paths):
        parser.error('Explicit split files must be distinct; omit --threshold-logits for exploratory reuse')
    # Check known original IDs globally across explicit splits, including cross-head routing.
    seen = set()
    for group in [fit] + ([selection] if args.threshold_logits else []) + ([audit] if audit else []):
        ids = {i for d in group.values() for i in d['origin_ids'] if i}
        if seen & ids:
            parser.error('origin_id overlap between fit/selection/audit')
        seen.update(ids)
    args.out.mkdir(parents=True, exist_ok=True)
    protected = [args.logits, args.threshold_logits, args.audit_logits]
    protected += list(args.classes.glob('*.json')) if args.classes.is_dir() else [args.classes]
    outputs = [args.out / n for n in ('temperature.json', 'threshold_sweep.csv', 'calibration_report.json')]
    if {p.resolve() for p in protected if p} & {p.resolve() for p in outputs}:
        parser.error('Output must not overwrite input files')
    report = {'schema_version': 1, 'preprocessing': args.preprocessing,
              'class_files_sha256': class_hashes,
              'inputs': {role: {'path': str(path.resolve()), 'sha256': sha256(path)}
                         for role, path in [('fit', args.logits), ('selection', args.threshold_logits),
                                            ('audit', args.audit_logits)] if path},
              'selection_reuses_fit': not bool(args.threshold_logits),
              'gate_definition': 'n_accept>0 and one-sided 95% exact binomial upper <=0.05',
              'threshold_grid': {'min': 0., 'max': 1., 'step': 0.01, 'acceptance': 'q>=threshold'},
              'deployment_approved': False,
              'limitations': ['Selection bounds are not final-audit guarantees; per-head, no multiple-comparison correction.',
                              'Each row must represent an independent labeled original; provenance requires external audit.',
                              'JSON values alone do not apply temperature or thresholds to the current verdict.'],
              'heads': {}}
    temperatures = {'schema_version': 1, 'heads': {}}
    sweep_rows = []
    for index, head in enumerate(sorted(fit), 1):
        data, names = fit[head], classes[head]
        temperature, optimization = fit_temperature(data['z'], data['y'])
        argmax = bool(np.array_equal(data['z'].argmax(1), (data['z'] / temperature).argmax(1)))
        rows, chosen = threshold_sweep(selection[head]['z'], selection[head]['y'], temperature, names)
        sweep_rows.extend({'head': head, **row} for row in rows)
        warnings = []
        counts = np.bincount(data['y'], minlength=len(names))
        if (counts < 59).any():
            warnings.append('Sparse/missing classes: no class-wise 5% risk guarantee; 59 is zero-error minimum only.')
        if optimization['boundary_fit']:
            warnings.append('Fit reached s search boundary; unstable/unbounded T requires more labels.')
        if not all(data['origin_ids']):
            warnings.append('Missing origin_id: independence and cross-split leakage cannot be verified.')
        if not args.threshold_logits:
            warnings.append('Exploratory only: fit data reused for threshold selection.')
        model = args.model_dir / f'efficientnet_lite0_{head}.onnx' if args.model_dir else None
        model_hash = sha256(model) if model else None
        record = {'T': temperature, 'classes': names, 'raw_model_sha256': model_hash,
                  'preprocessing': args.preprocessing, 'fit_sha256': sha256(args.logits),
                  'n': len(data['y']), 'class_counts': {c: int(counts[i]) for i, c in enumerate(names)},
                  'optimization': optimization, 'argmax_preserved': argmax}
        temperatures['heads'][head] = record
        head_report = {**record, 'fit': describe(data, names, temperature),
                       'selection': describe(selection[head], names, temperature),
                       'selected_threshold': chosen['threshold'] if chosen else None,
                       'selection_result': chosen,
                       'threshold_status': 'candidate_requires_independent_audit' if chosen else 'no_approved_threshold',
                       'warnings': warnings, 'final_audit': None}
        if audit:
            a = audit[head]
            head_report['final_audit'] = {'metrics': describe(a, names, temperature),
                                         'fixed_threshold_result': threshold_row(a['z'], a['y'], temperature, names,
                                                                                chosen['threshold']) if chosen else None}
        report['heads'][head] = head_report
        print(f'processed {index}/{len(fit)} ({index / len(fit):.1%}) {head} '
              f'T={temperature:.10g} threshold={head_report["selected_threshold"]}', flush=True)
    write_json(outputs[0], temperatures)
    with outputs[1].open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(sweep_rows[0]))
        writer.writeheader()
        for row in sweep_rows:
            writer.writerow({**row, 'per_class': json.dumps(row['per_class'], ensure_ascii=False)})
    write_json(outputs[2], report)


if __name__ == '__main__':
    main()
