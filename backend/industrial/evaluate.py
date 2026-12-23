"""Evaluate single-target industrial detectors on a locked, source-grouped YOLO split.

Run from backend with python -m industrial.evaluate DATASET WEIGHTS.
Only load trusted local training outputs. All channels are pooled as proposals
for a single localization task, never interpreted as equipment states.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(root):
    records = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    by_split = {'train': [], 'val': [], 'test': []}
    seen, groups = set(), {}
    for row in records:
        name, split, group = row['image'], row['split'], row['group']
        if not group or groups.setdefault(group, split) != split:
            raise ValueError('Missing group or source group crosses splits')
        if split not in by_split or Path(name).name != name or not name.endswith('.jpg'):
            raise ValueError('Invalid split or image name')
        image = root / 'images' / split / name
        label = root / 'labels' / split / (image.stem + '.txt')
        sha = digest(image)
        if sha in seen or sha != row['sha256'] or digest(label) != row['label']:
            raise ValueError(f'Duplicate image or modified file: {name}')
        seen.add(sha)
        targets = []
        for line in label.read_text(encoding='utf-8-sig').splitlines():
            cls, x, y, w, h = map(float, line.split())
            if not (cls == 0 and w > 0 and h > 0 and
                    w/2 - 1e-7 <= x <= 1 - w/2 + 1e-7 and h/2 - 1e-7 <= y <= 1 - h/2 + 1e-7):
                raise ValueError(f'Invalid single-class box: {name}')
            targets.append([x-w/2, y-h/2, x+w/2, y+h/2])
        by_split[split].append((image, targets))
    for split, samples in by_split.items():
        actual = {p for p in (root / 'images' / split).rglob('*')
                  if p.suffix.lower() in {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tif', '.tiff'}}
        if {p for p, _ in samples} != actual or not any(boxes for _, boxes in samples):
            raise ValueError(f'Incomplete manifest or missing positives in {split}')
    return by_split


def overlap(a, b):
    x, y, r, s = a
    u, v, w, h = b
    inter = max(0, min(r, w)-max(x, u)) * max(0, min(s, h)-max(y, v))
    return inter / ((r-x)*(s-y) + (w-u)*(h-v) - inter)


def metrics(cases, name, threshold=.25):
    """cases contain (image name, xyxy targets, scored predictions), one entry per image."""
    if not 0 <= threshold <= 1:
        raise ValueError('Invalid confidence')
    count = sum(len(gt) for _, gt, _ in cases)
    if not count:
        raise ValueError('Test split needs positive examples')
    hits = []
    tp = fp = negatives = false_images = 0
    levels = np.arange(50, 96, 5) / 100
    for _, gt, predictions in cases:
        available = np.ones((len(levels), len(gt)), dtype=bool)
        negatives += not gt
        bad = False
        for pred in sorted(predictions, key=lambda d: -d['confidence']):
            conf, box = pred['confidence'], pred['bbox']
            if not (0 <= conf <= 1 and all(map(math.isfinite, box)) and box[0] < box[2] and box[1] < box[3]):
                raise ValueError('Invalid detection')
            matched = np.zeros(len(levels), dtype=bool)
            if gt:
                ious = available * np.array([overlap(box, target) for target in gt])
                best = ious.argmax(axis=1)
                matched = ious.max(axis=1) >= levels
                available[matched, best[matched]] = False
            hits.append((conf, matched))
            if conf >= threshold:
                tp += int(matched[0])
                fp += int(not matched[0])
                bad = True
        false_images += int(not gt and bad)
    aps = []
    ordered = sorted(hits, key=lambda pair: -pair[0])
    for j in range(len(levels)):
        cumulative = np.cumsum([match[j] for _, match in ordered])
        precision = cumulative / np.arange(1, len(ordered)+1)
        envelope = np.maximum.accumulate(precision[::-1])[::-1]
        indices = np.searchsorted(cumulative / count, np.arange(101) / 100)
        aps.append(float(np.append(envelope, 0.)[indices].mean()))
    stats = dict(TP=tp, FP=fp, FN=count-tp, negative=negatives, falseImages=false_images,
                 precision=tp/max(1, tp+fp), recall=tp/count, f1=2*tp/(count+tp+fp))
    mean_ap = sum(aps)/len(aps)
    return dict(stats, count=len(cases), mAP50=aps[0], mAP5095=mean_ap, threshold=threshold,
                classes=[dict(stats, category=name, AP50=aps[0], AP5095=mean_ap)])


def visible_predictions(rows):
    # Ultralytics clips padding predictions to the border after NMS. Like
    # SE5, discard only collapsed boxes. Invalid numbers must still fail.
    for x, y, right, bottom, score, _ in rows:
        if not all(map(math.isfinite, (x, y, right, bottom, score))):
            raise ValueError('Non-finite prediction')
        if right > x and bottom > y:
            yield dict(bbox=[x, y, right, bottom], confidence=score)


def predictor(weights, device):
    if weights.suffix == '.onnx':
        from services import se5_detection as se5
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        providers = ['CPUExecutionProvider']
        if device != 'cpu':
            import torch
            if not torch.cuda.is_available():
                raise RuntimeError('GPU unavailable')
            providers.insert(0, ('CUDAExecutionProvider', dict(device_id=int(device), use_tf32='0',
                                                               cudnn_conv_algo_search='HEURISTIC')))
        session = ort.InferenceSession(str(weights), opts, providers=providers)
        if device != 'cpu' and session.get_providers()[0] != 'CUDAExecutionProvider':
            raise RuntimeError('ORT GPU unavailable')
        return lambda image: se5._predict(session, image, .001, .4)
    if weights.suffix != '.pt':
        raise ValueError('Expected .pt or .onnx')
    from ultralytics import YOLO
    detector = YOLO(str(weights))

    def detect(image):
        res = detector.predict(image, conf=.001, iou=.4, imgsz=640, rect=False,
                               device=device, verbose=False, max_det=300)[0]
        return list(visible_predictions(res.boxes.data.tolist()))
    return detect


def evaluate(root, weights, split, name, device='0'):
    import cv2
    data = verify(root)
    if split not in ('val', 'test'):
        raise ValueError('Use validation or test')
    predict = predictor(weights, device)
    cases = []
    for path, boxes in sorted(data[split]):
        frame = cv2.imread(str(path))
        if frame is None:
            raise ValueError(f'Cannot decode {path.name}')
        h, w = frame.shape[:2]
        gt = [[x*w, y*h, r*w, b*h] for x, y, r, b in boxes]
        cases.append((path.name, gt, predict(frame)))
    report = metrics(cases, name)
    report.update(split=split, group='single-v1-' + digest(root / 'manifest.json'), sha256=digest(weights))
    return report, cases


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('weights', type=Path)
    parser.add_argument('--split', choices=['val', 'test'], default='val')
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--name', default='target')
    args = parser.parse_args()
    result, _ = evaluate(args.dataset, args.weights, args.split, args.name, args.device)
    print(json.dumps(result, ensure_ascii=False))
