#!/usr/bin/env python3
"""Classifier2 A: existing 224px checkpoints -> full fine-tuning -> verified ONNX.

No ImageNet download; class indices are the deployment JSON contract.
Supplement draws are exactly ~7.5% of each epoch (replacement within source).
"""
import argparse
import csv
import hashlib
import json
import math
import random
from collections import Counter
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import timm
import torch
from PIL import Image
from torch import nn
from torch.utils.data import DataLoader, Dataset, Sampler
from torchvision import transforms as T
from torchvision.transforms import InterpolationMode
from tqdm.auto import tqdm

from colab_utils import (clear_deployment, deployment_names, digest, finish_head,
                         resolve_head_dir, write_json, write_metadata)

CLASSES = {
    'glass_color_9class': ['brown', 'brown_multi', 'green', 'green_multi', 'other',
                         'reuse', 'reuse_multi', 'white', 'white_multi'],
    'pet_state': ['clean', 'dirty', 'labeled', 'labeled_dirty'],
    'plastic_state': ['clean', 'dirty'],
    'vinyl_state': ['clean', 'dirty'],
    'paper_state': ['clean', 'dirty'],
    'cup_state': ['clean', 'dirty'],
    'foam_sort': ['colored', 'white_clean', 'white_dirty'],
    'can_state': ['clean', 'dirty'],
}
MODEL = 'efficientnet_lite0.ra_in1k'
MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]
SIZE, PATIENCE, SUPPLEMENT_RATIO = 224, 5, 0.075
EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tif', '.tiff'}


def seed_all(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True


def scan(root, classes, required=True):
    if not root.is_dir():
        if required:
            raise FileNotFoundError(root)
        return []
    unknown = [p.name for p in root.iterdir()
               if p.is_dir() and not p.name.startswith('.') and p.name not in classes]
    if unknown:
        raise ValueError(f'Unknown class directories in {root}: {unknown}')
    rows = []
    for label, name in enumerate(classes):
        folder = root / name
        files = sorted(p for p in folder.rglob('*')
                       if p.is_file() and p.suffix.lower() in EXTENSIONS)
        if required and not files:
            raise ValueError(f'Empty/missing class: {folder}')
        rows.extend((p, label) for p in files)
    return rows


def prepare_data(args, head):
    classes = CLASSES[head]
    base_dir = resolve_head_dir(args.data_root, head)
    base_train = scan(base_dir / 'train', classes)
    val = scan(base_dir / 'val', classes)
    supplement_dir = resolve_head_dir(args.supplement_root, head)
    if head == 'glass_color_9class':
        # Unsorted glass has no color labels: inference-only holdout, never train.
        supplement = [(p, -1) for p in sorted(supplement_dir.rglob('*'))
                      if p.is_file() and p.suffix.lower() in EXTENSIONS]
    else:
        supplement = scan(supplement_dir, classes, required=False)
    if not supplement:
        raise ValueError(f'No supplement images: {supplement_dir}')
    hashes = {}
    paths = sorted({p for p, _ in base_train + val + supplement})
    for p in tqdm(paths, desc=f'{head} SHA256', unit='image'):
        hashes[p] = digest(p)
    # Same bytes, different labels are an error, including train/val conflicts.
    labels = {}
    for p, y in base_train + val + supplement:
        if y < 0:
            continue
        key = hashes[p]
        if key in labels and labels[key] != y:
            raise ValueError(f'Conflicting labels for duplicate content: {p}')
        labels[key] = y
    val_hashes = {hashes[p] for p, _ in val}
    seen = set(val_hashes)
    train = []
    for p, y in base_train:
        if hashes[p] not in seen:
            train.append((p, y))
            seen.add(hashes[p])
    # Keep the existing validation set intact. Deduplicate only training inputs.
    supplemental_unique = []
    for p, y in supplement:
        if hashes[p] not in seen:
            supplemental_unique.append((p, y))
            seen.add(hashes[p])
    holdout, mixed = [], []
    if head == 'glass_color_9class':
        holdout = supplemental_unique
    else:
        # Content-based deterministic split; a source image has only one role.
        for y in range(len(classes)):
            group = sorted((r for r in supplemental_unique if r[1] == y),
                           key=lambda r: hashlib.sha256(
                               f'{args.seed}:{hashes[r[0]]}'.encode()).hexdigest())
            n_holdout = max(1, math.ceil(len(group) * 0.2)) if group else 0
            holdout.extend(group[:n_holdout])
            mixed.extend(group[n_holdout:])
        if not mixed:
            raise ValueError(f'{head}: no supplement left for train after holdout split')
    if set(y for _, y in train) != set(range(len(classes))):
        raise ValueError(f'{head}: base class empty after leakage removal')
    def fingerprint(rows):
        return hashlib.sha256(json.dumps(sorted((hashes[p], y) for p, y in rows))
                              .encode()).hexdigest()
    info = {
        'base_train_original': len(base_train), 'base_train_retained': len(train),
        'base_train_removed': len(base_train) - len(train), 'val': len(val),
        'supplement_original': len(supplement), 'supplement_train': len(mixed),
        'supplement_holdout': len(holdout),
        'supplement_duplicates_removed': len(supplement) - len(supplemental_unique),
        'base_class_counts': dict(Counter(classes[y] for _, y in train)),
        'supplement_class_counts': dict(Counter(classes[y] for _, y in mixed)),
        'fingerprints': {name: fingerprint(rows) for name, rows in
                         [('train', train), ('val', val), ('mixed', mixed),
                          ('holdout', holdout)]},
        'leakage_check': 'SHA256 exact-file duplicates; derived/recropped originals require manual audit',
    }
    print(json.dumps(info, ensure_ascii=False), flush=True)
    return train, mixed, val, holdout, info


class Images(Dataset):
    def __init__(self, rows, train=False):
        self.rows = rows
        ops = [T.Resize((SIZE, SIZE), interpolation=InterpolationMode.BICUBIC)]
        if train:
            # "normal" jitter amplitudes are not specified in archived config.
            ops += [T.RandomHorizontalFlip(), T.RandomRotation(15),
                    T.ColorJitter(brightness=0.2, contrast=0.2, saturation=0.2, hue=0.1)]
        self.transform = T.Compose(ops + [T.ToTensor(), T.Normalize(MEAN, STD)])

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        p, y = self.rows[index]
        with Image.open(p) as image:
            x = self.transform(image.convert('RGB'))
        return x, y


class MixedSampler(Sampler):
    """Exact source quota; inverse-frequency class draws within each source."""
    def __init__(self, base, supplement, seed):
        self.n_base = len(base)
        self.n_supplement = round(self.n_base * SUPPLEMENT_RATIO / (1 - SUPPLEMENT_RATIO)) if supplement else 0
        self.seed, self.epoch = seed, 0
        self.weights = []
        for rows in (base, supplement):
            counts = Counter(y for _, y in rows)
            self.weights.append(torch.tensor([1.0 / counts[y] for _, y in rows], dtype=torch.double))

    def __len__(self):
        return self.n_base + self.n_supplement

    def __iter__(self):
        g = torch.Generator().manual_seed(self.seed + self.epoch)
        base = torch.multinomial(self.weights[0], self.n_base, replacement=True, generator=g)
        if self.n_supplement:
            extra = torch.multinomial(self.weights[1], self.n_supplement, replacement=True, generator=g)
            indices = torch.cat((base, extra + self.n_base))
        else:
            # Glass preserves base quota with one shuffled pass, no resampling.
            indices = torch.randperm(self.n_base, generator=g)
        return iter(indices[torch.randperm(len(indices), generator=g)].tolist())


def loader(rows, batch, train=False, sampler=None):
    return DataLoader(Images(rows, train), batch_size=batch, sampler=sampler,
                      shuffle=False, num_workers=2, pin_memory=torch.cuda.is_available())


def load_checkpoint(path, classes):
    ckpt = torch.load(path, map_location='cpu', weights_only=True)
    expected = {c: i for i, c in enumerate(classes)}
    if isinstance(ckpt, dict) and 'class_to_idx' in ckpt and ckpt['class_to_idx'] != expected:
        raise ValueError(f'Checkpoint class order mismatch: {path}')
    if isinstance(ckpt, dict) and 'classes' in ckpt and ckpt['classes'] != classes:
        raise ValueError(f'Checkpoint classes mismatch: {path}')
    state = ckpt.get('model_state_dict', ckpt)
    model = timm.create_model(MODEL, pretrained=False, num_classes=len(classes))
    model.load_state_dict(state, strict=True)
    for parameter in model.parameters():
        parameter.requires_grad_(True)
    return model


@torch.no_grad()
def evaluate(model, batches, device, nclass, desc):
    model.eval()
    confusion = torch.zeros(nclass, nclass, dtype=torch.long)
    loss_sum, count = 0.0, 0
    for x, y in tqdm(batches, desc=desc, unit='batch'):
        logits = model(x.to(device, non_blocking=True))
        loss_sum += nn.functional.cross_entropy(logits, y.to(device), reduction='sum').item()
        pred = logits.argmax(1).cpu()
        confusion += torch.bincount(y * nclass + pred, minlength=nclass * nclass).reshape(nclass, nclass)
        count += len(y)
    return loss_sum / count, confusion.diag().sum().item() / count, confusion


def save_confusion(path, matrix, classes):
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['true/predicted'] + classes)
        writer.writerows([name] + row for name, row in zip(classes, matrix.tolist()))


def export_and_verify(model, head, out, val_loader):
    model = model.cpu().eval()
    stem = f'efficientnet_lite0_{head}'
    path = out / f'{stem}.onnx'
    generator = torch.Generator().manual_seed(42)
    dummy = torch.randn(1, 3, SIZE, SIZE, generator=generator)
    report = {'head': head, 'opset': 18, 'threshold': 1e-4, 'ok': False, 'cases': []}
    try:
        torch.onnx.export(model, dummy, str(path), input_names=['input'], output_names=['logits'],
                          dynamic_axes={'input': {0: 'batch'}, 'logits': {0: 'batch'}},
                          opset_version=18, dynamo=False)
        onnx.checker.check_model(str(path))
        session = ort.InferenceSession(str(path), providers=['CPUExecutionProvider'])
        real = next(iter(val_loader))[0][:4]
        for name, x in [('random_batch1', dummy),
                        ('random_batch4', torch.randn(4, 3, SIZE, SIZE, generator=generator)),
                        ('val_batch', real)]:
            with torch.no_grad():
                ref = model(x).numpy()
            got = session.run(['logits'], {'input': x.numpy()})[0]
            difference = float(np.max(np.abs(ref - got)))
            top1 = bool(np.array_equal(ref.argmax(1), got.argmax(1)))
            report['cases'].append({'name': name, 'batch': len(x),
                                    'max_abs_diff': difference, 'top1_match': top1,
                                    'ok': bool(np.isfinite(difference) and difference < 1e-4 and top1)})
        report['max_abs_diff'] = max(c['max_abs_diff'] for c in report['cases'])
        report['top1_match'] = all(c['top1_match'] for c in report['cases'])
        report['ok'] = all(c['ok'] for c in report['cases'])
        write_metadata(out, head, {
            'head': head, 'classes': CLASSES[head],
            'class_to_idx': {c: i for i, c in enumerate(CLASSES[head])},
            'image_size': SIZE, 'mean': MEAN, 'std': STD, 'interpolation': 'bicubic',
            'model': MODEL, 'source': 'classifier2 A full fine-tune best val',
        })
    except Exception as error:
        report['error'] = f'{type(error).__name__}: {error}'
        write_json(out / 'verify_report.json', report)
        raise
    write_json(out / 'verify_report.json', report)
    if not report['ok']:
        raise RuntimeError(f'{head}: ONNX parity failed; see {out / "verify_report.json"}')
    return report


def train_head(args, head):
    seed_all(args.seed)
    classes = CLASSES[head]
    out = args.out / head
    out.mkdir(parents=True, exist_ok=True)
    weights = args.weights_dir / f'efficientnet_lite0_{head}.pth'
    if not weights.is_file():
        weights = args.weights_dir / f'{head}.pth'  # existing exporter also uses this name
    if not weights.is_file():
        raise FileNotFoundError(f'No existing checkpoint for {head} in {args.weights_dir}')
    base, supplement, val, holdout, data_info = prepare_data(args, head)
    sampler = MixedSampler(base, supplement, args.seed)
    ratio = sampler.n_supplement / len(sampler)
    if supplement and not 0.05 <= ratio <= 0.10:
        raise ValueError(f'Invalid epoch supplement ratio: {ratio}')
    config = {
        'head': head, 'model': MODEL, 'classes': classes,
        'class_to_idx': {c: i for i, c in enumerate(classes)},
        'image_size': SIZE, 'mean': MEAN, 'std': STD, 'interpolation': 'bicubic',
        'optimizer': 'AdamW', 'weight_decay': 0, 'lr': args.lr, 'batch': args.batch,
        'epochs': args.epochs, 'patience': PATIENCE, 'seed': args.seed,
        'scheduler': 'CosineAnnealingLR', 'amp': torch.cuda.is_available(),
        'freeze': False, 'train_transform': 'resize_flip_rotate15_jitter_normalize_v1',
        'jitter_assumption': [0.2, 0.2, 0.2, 0.1],
        'val_transform': 'resize_normalize_v1', 'supplement_epoch_fraction': ratio,
        'base_draws': sampler.n_base, 'supplement_draws': sampler.n_supplement,
        'weights_sha256': digest(weights), 'data': data_info,
        'implementation_sha256': digest(Path(__file__)),
        'helpers_sha256': digest(Path(__file__).with_name('colab_utils.py')),
        'torch_version': str(torch.__version__), 'timm_version': timm.__version__,
    }
    signature = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    done = out / 'completed.json'
    raw_required = [f'efficientnet_lite0_{head}.pth', 'history.csv', 'confusion_matrix.csv',
                    'holdout_metrics.json', 'config.json']
    raw_required += (['glass_holdout_predictions.csv'] if head == 'glass_color_9class'
                     else ['holdout_confusion_matrix.csv'] if holdout else [])
    if done.exists():
        old = json.loads(done.read_text())
        status = old.get('status')
        required = raw_required + ['verify_report.json']
        if status == 'completed':
            required += deployment_names(head)
        if (status in ('completed', 'regressed') and old.get('signature') == signature
                and all((out / name).is_file() and digest(out / name) == old.get('artifacts', {}).get(name)
                        for name in required)):
            report = json.loads((out / 'verify_report.json').read_text())
            if status == 'regressed' and not any((out / name).exists() for name in deployment_names(head)):
                return 'regressed', report
            if status == 'completed' and report.get('ok'):
                return 'skipped', report
    # A partial head is retrained from the supplied original checkpoint.
    done.unlink(missing_ok=True)
    clear_deployment(out, head)
    write_json(out / 'config.json', config)
    model = load_checkpoint(weights, classes)
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    model.to(device)
    train_batches = loader(base + supplement, args.batch, train=True, sampler=sampler)
    val_batches = loader(val, args.batch)
    _, baseline, _ = evaluate(model, val_batches, device, len(classes), f'{head} baseline')
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)
    scaler = torch.amp.GradScaler('cuda', enabled=device.type == 'cuda')
    best, stale, best_epoch = -1.0, 0, 0
    best_path = out / f'efficientnet_lite0_{head}.pth'
    with (out / 'history.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['epoch', 'lr', 'train_loss', 'train_acc', 'val_loss', 'val_acc'])
        for epoch in range(1, args.epochs + 1):
            sampler.epoch = epoch - 1
            model.train()
            loss_sum, correct, count = 0.0, 0, 0
            lr = optimizer.param_groups[0]['lr']
            for x, y in tqdm(train_batches, desc=f'{head} epoch {epoch}/{args.epochs}', unit='batch'):
                x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
                optimizer.zero_grad(set_to_none=True)
                with torch.autocast(device_type=device.type, enabled=device.type == 'cuda'):
                    logits = model(x)
                    loss = nn.functional.cross_entropy(logits, y)
                scaler.scale(loss).backward()
                scaler.step(optimizer)
                scaler.update()
                loss_sum += loss.item() * len(y)
                correct += (logits.argmax(1) == y).sum().item()
                count += len(y)
            val_loss, val_acc, _ = evaluate(model, val_batches, device, len(classes), f'{head} val')
            writer.writerow([epoch, lr, loss_sum / count, correct / count, val_loss, val_acc])
            f.flush()
            if val_acc > best:
                best, stale, best_epoch = val_acc, 0, epoch
                checkpoint = {'model_state_dict': {k: v.detach().cpu() for k, v in model.state_dict().items()},
                              'classes': classes, 'class_to_idx': config['class_to_idx'],
                              'epoch': epoch, 'val_acc': best, 'config': config}
                temporary = best_path.with_suffix('.pth.tmp')
                torch.save(checkpoint, temporary)
                temporary.replace(best_path)
            else:
                stale += 1
            scheduler.step()
            print(f'{head}: epoch={epoch}/{args.epochs} val_acc={val_acc:.6f} '
                  f'best={best:.6f} stale={stale}/{PATIENCE}', flush=True)
            if stale >= PATIENCE:
                break
        if stale >= PATIENCE:
            print(f'{head}: early stopped; completed epochs {epoch}/{args.epochs}', flush=True)
    model = load_checkpoint(best_path, classes).to(device)
    _, final_acc, matrix = evaluate(model, val_batches, device, len(classes), f'{head} best val')
    save_confusion(out / 'confusion_matrix.csv', matrix, classes)
    metrics = {'baseline_val_acc': baseline, 'best_val_acc': final_acc, 'best_epoch': best_epoch,
               'improved_over_baseline': final_acc > baseline, 'holdout_count': len(holdout)}
    if holdout and head != 'glass_color_9class':
        loss, acc, matrix = evaluate(model, loader(holdout, args.batch), device, len(classes), f'{head} holdout')
        metrics.update(holdout_loss=loss, holdout_acc=acc)
        save_confusion(out / 'holdout_confusion_matrix.csv', matrix, classes)
    elif head == 'glass_color_9class':
        metrics.update(holdout_acc=None, reason='Unsorted glass: no ground-truth color; predictions only')
        model.eval()
        with (out / 'glass_holdout_predictions.csv').open('w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['path', 'predicted_class', 'confidence'])
            offset = 0
            with torch.no_grad():
                for x, _ in tqdm(loader(holdout, args.batch), desc='glass unsorted holdout', unit='batch'):
                    probability, pred = model(x.to(device)).softmax(1).max(1)
                    for j, (index, score) in enumerate(zip(pred.cpu().tolist(), probability.cpu().tolist())):
                        writer.writerow([str(holdout[offset + j][0]), classes[index], score])
                    offset += len(x)
    write_json(out / 'holdout_metrics.json', metrics)
    status, report = finish_head(out, head, baseline, final_acc, signature, raw_required,
                                 lambda: export_and_verify(model, head, out, val_batches))
    del model, optimizer, scaler
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return status, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--head', choices=list(CLASSES))
    group.add_argument('--all', action='store_true')
    parser.add_argument('--data-root', type=Path, default=Path('/media/hg/Crucial X6/Ubuntu/classifier2'))
    parser.add_argument('--supplement-root', type=Path, default=Path.home() / 'Desktop/2차파인튠_자료/307_sample_2차')
    parser.add_argument('--weights-dir', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--batch', type=int, default=64)
    parser.add_argument('--epochs', type=int, default=30)
    parser.add_argument('--lr', type=float, default=3e-4)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.batch <= 0 or args.epochs <= 0 or not math.isfinite(args.lr) or args.lr <= 0:
        parser.error('batch, epochs and lr must be positive and finite')
    for key in ('data_root', 'supplement_root', 'weights_dir', 'out'):
        setattr(args, key, getattr(args, key).expanduser().resolve())
    # Prevent accidental destruction of source data/checkpoints.
    for source in (args.data_root, args.supplement_root, args.weights_dir):
        if args.out == source or source in args.out.parents or args.out in source.parents:
            parser.error(f'--out must be disjoint from input directory: {source}')
    args.out.mkdir(parents=True, exist_ok=True)
    heads = list(CLASSES) if args.all else [args.head]
    reports = {}
    summary_path = args.out / 'verify_report.json'
    if summary_path.exists():
        reports = json.loads(summary_path.read_text())
    counts = {'completed': 0, 'skipped': 0, 'regressed': 0, 'failed': 0}
    for index, head in enumerate(heads, 1):
        try:
            status, report = train_head(args, head)
            counts[status] += 1
            reports[head] = report
        except Exception as error:
            counts['failed'] += 1
            reports[head] = {'ok': False, 'error': f'{type(error).__name__}: {error}'}
            print(f'{head}: FAILED {error}', flush=True)
        write_json(summary_path, reports)
        write_json(args.out / 'run_summary.json', {'processed': index, 'total': len(heads), **counts})
        print(f'processed {index}/{len(heads)} ({index / len(heads):.1%}) {counts}', flush=True)
    if counts['failed']:
        raise SystemExit(f'{counts["failed"]} head(s) failed; see {summary_path}')


if __name__ == '__main__':
    main()
