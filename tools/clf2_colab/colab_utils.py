"""Training path/artifact policy, importable without torch or NumPy."""
import hashlib
import json
import math
from pathlib import Path


def resolve_head_dir(root, head):
    root = Path(root)
    canonical = root / head
    if canonical.is_dir():
        return canonical
    if head == 'glass_color_9class' and (root / 'glass_color').is_dir():
        return root / 'glass_color'
    raise FileNotFoundError(f'Head directory missing: {canonical}')


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def write_json(path, value):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temp.replace(path)


def deployment_names(head):
    return [f'efficientnet_lite0_{head}.onnx', f'efficientnet_lite0_{head}.json', f'{head}.json']


def clear_deployment(out, head):
    for name in deployment_names(head):
        (out / name).unlink(missing_ok=True)


def write_metadata(out, head, metadata):
    write_json(out / f'efficientnet_lite0_{head}.json', metadata)
    write_json(out / f'{head}.json', metadata)


def finish_head(out, head, baseline, best, signature, raw_required, export):
    improved = math.isfinite(best) and math.isfinite(baseline) and best > baseline
    if improved:
        report = export()
        if not report.get('ok'):
            raise RuntimeError(f'{head}: ONNX verification failed')
        status = 'completed'
        required = raw_required + deployment_names(head)
    else:
        clear_deployment(out, head)
        status = 'regressed'
        report = {'head': head, 'ok': False, 'status': status, 'exported': False,
                  'baseline_val_acc': baseline, 'best_val_acc': best,
                  'reason': 'No strict improvement over the measured starting-checkpoint baseline'}
        required = list(raw_required)
    report['status'] = status
    write_json(out / 'verify_report.json', report)
    required = list(dict.fromkeys(required + ['verify_report.json']))
    write_json(out / 'completed.json', {
        'status': status, 'signature': signature,
        'artifacts': {name: digest(out / name) for name in required},
    })
    return status, report
