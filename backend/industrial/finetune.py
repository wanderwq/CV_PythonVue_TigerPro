"""Offline industrial experiments. Use verified local weights and a new output folder."""
import argparse
import json
from pathlib import Path

from industrial.evaluate import digest, verify


def multi_loss(boxes, logits, gt, centers):
    """Assign up to five nearby anchors per target, resolving collisions by cost."""
    import torch
    from torch.nn import functional as F
    from torchvision.ops import box_iou

    target = torch.zeros_like(logits)
    reg = logits.new_zeros(())
    positives = 0
    if len(gt):
        truth, classes = gt[:, 1:], gt[:, 0].long()
        with torch.no_grad():
            scores = logits[:, classes].T.sigmoid()
            iou = box_iou(truth, boxes)
            mid = (truth[:, :2] + truth[:, 2:]) / 2
            size = (truth[:, None, 2:] - truth[:, None, :2]).clamp(min=6)
            distance = ((centers - mid[:, None]) / size).abs()
            cost = 4*(1-iou) - .3*torch.log(scores+1e-8) + distance.sum(-1) + 6*(distance.amax(-1) > .52)
            near = cost.topk(min(5, len(boxes)), dim=1, largest=False).indices
            mask = torch.zeros_like(cost, dtype=torch.bool).scatter_(1, near, True)
            mask &= distance.amax(-1) < .62
            mask.scatter_(1, near[:, :1], True)
            cols = torch.where(mask.any(0))[0]
            rows = cost.masked_fill(~mask, float('inf'))[:, cols].argmin(0)
            target[cols, classes[rows]] = .35 + .65*iou[rows, cols]
            positives = len(cols)
        chosen = boxes[cols]
        reg = (1-box_iou(truth[rows], chosen).diag()).mean()
        reg = reg + (chosen-truth[rows]).abs().sum()/128/positives
    cls = F.binary_cross_entropy_with_logits(logits, target, reduction='none')
    cls = torch.where(target > 0, cls, .6*logits.sigmoid().square()*cls)
    return torch.stack((cls.sum()/max(3, positives), reg))


def train_heads(root, weights, output, name, phase, device):
    import torch
    from services import kyeeai_training as kt
    from services.kyeeai_profiles import GRAPHS

    sha = digest(weights)
    if sha not in GRAPHS:
        raise ValueError('Expected a verified original ONNX graph')
    key, w, h, count = GRAPHS[sha]
    coal = key == 'bm-coal-other'
    torch.manual_seed(178)
    hp = dict(classes=[name], channelMap=[0 if count == 1 else -1], device=device,
              imgsz=w, height=h, batch=6, sha256=sha, patience=14 if coal else 0)
    if phase == 'A':
        hp.update(lr0=.002, box_lr=.00035, epochs=26)
    else:
        hp.update(lr0=.004, box_lr=.00085, epochs=45)
    (output/'hp.json').write_text(json.dumps(hp, ensure_ascii=False), encoding='utf-8')
    kt.fit(weights, root, output, output/'weights/best.onnx', hp, lambda: None, lambda *_: None, print,
           loss_fn=kt.loss if phase == 'A' else multi_loss)


def train_full(root, weights, output, name, phase, device, samples):
    import yaml
    from ultralytics import YOLO

    if weights.name != 'yolo11n.pt' or not weights.is_file():
        raise ValueError('Provide a trusted local yolo11n.pt')
    train = 'images/train'
    if phase == 'D':
        # Repeat sampling only within train. Do not inflate unique sample counts.
        repeat = output/'repeat.txt'
        repeat.write_text(''.join(f'{p}\n' for p, _ in sorted(samples['train'])) * 5, encoding='utf-8')
        train = str(repeat)
    data = output/'data.yaml'
    config = dict(path=str(root), train=train, val='images/val', names=[name])
    data.write_text(yaml.safe_dump(config, allow_unicode=True), encoding='utf-8')
    large = len(samples['train']) >= 100
    epochs, lr = {'C': (40 if large else 65, .00085), 'D': (36, .00055), 'E': (32, .00065)}[phase]
    model = YOLO(str(weights))
    model.train(data=str(data), project=str(output), name='run', epochs=epochs, imgsz=640,
                batch=12 if large else 6, device=device, workers=3, cache='ram', amp=False,
                freeze=0, optimizer='AdamW', lr0=lr, lrf=.10, cos_lr=True, weight_decay=.0005,
                warmup_epochs=2, patience=22 if phase == 'D' else 16, mosaic=.45 if phase == 'C' else .25,
                close_mosaic=8, scale=.29 if phase == 'D' else .4, translate=.08 if phase == 'D' else .1,
                fliplr=.5, hsv_s=.38, hsv_v=.47 if phase == 'E' else .35, seed=910 if phase == 'D' else 420,
                plots=False, verbose=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('weights', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--phase', choices=list('ABCDE'), required=True)
    parser.add_argument('--name', required=True)
    parser.add_argument('--device', default='0')
    args = parser.parse_args()
    root = args.dataset.resolve()
    samples = verify(root)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    if args.phase in 'AB':
        train_heads(root, args.weights.resolve(), output, args.name, args.phase, args.device)
    else:
        train_full(root, args.weights.resolve(), output, args.name, args.phase, args.device, samples)
