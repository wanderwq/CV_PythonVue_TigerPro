"""Fine-tune the three box and classification projections of verified kyeeai ONNX detectors."""
import csv
import random

import cv2
import numpy as np
import onnx
import onnxruntime as ort
import torch
from onnx import numpy_helper
from scipy.optimize import linear_sum_assignment
from torch import nn
from torch.nn import functional as F
from torchvision.ops import batched_nms, box_iou

from services.training import IMG_EXTENSIONS


def session(graph):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    return ort.InferenceSession(graph.SerializeToString(), options, providers=["CPUExecutionProvider"])


class Detector(nn.Module):
    """ORT produces frozen feature maps. Torch trains projections, including DFL box heads."""
    def __init__(self, path, channels, device):
        super().__init__()
        self.path = path
        graph = onnx.load(str(path), load_external_data=False)
        weights = {x.name: numpy_helper.to_array(x) for x in graph.graph.initializer}
        nodes = {k: n for n in graph.graph.node for k in n.output}
        self.inputs, self.keys = [], []
        self.heads = nn.ModuleList()
        self.device = device
        # Outputs at strides 8, 16 and 32 are Concat(box, sigmoid(class)).
        for node in graph.graph.node:
            if node.op_type != "Concat" or len(node.input) != 2:
                continue
            box, sigmoid = [nodes.get(k) for k in node.input]
            if not (box and sigmoid and box.op_type == "Conv" and sigmoid.op_type == "Sigmoid"):
                continue
            for layer, is_cls in ((box, False), (nodes[sigmoid.input[0]], True)):
                feature, w, b = layer.input
                kernel, bias = weights[w], weights[b]
                if kernel.shape[2:] != (1, 1) or layer.op_type != "Conv":
                    raise ValueError("不支持的输出层")
                linear = nn.Linear(kernel.shape[1], len(channels) if is_cls else len(bias))
                with torch.no_grad():
                    for i, source in enumerate(channels if is_cls else range(len(bias))):
                        if source == -1:
                            linear.weight[i].normal_(std=.01)
                            linear.bias[i] = -6
                        else:
                            linear.weight[i].copy_(torch.tensor(kernel[source, :, 0, 0]))
                            linear.bias[i] = float(bias[source])
                self.heads.append(linear)
                self.inputs.append(feature)
                self.keys.append((w, b))
        if len(self.heads) != 6:
            raise ValueError("未找到三组检测头")
        self.size = tuple(d.dim_value for d in graph.graph.input[0].type.tensor_type.shape.dim)[2:][::-1]
        w, h = self.size
        grids, strides = [], []
        for step in (8, 16, 32):
            y, x = torch.meshgrid(torch.arange(h // step), torch.arange(w // step), indexing="ij")
            grids.append(torch.stack((x, y), -1).reshape(-1, 2).float() + .5)
            strides.append(torch.full((x.numel(), 1), float(step)))
        self.strides = torch.cat(strides).to(device)
        self.centers = torch.cat(grids).to(device) * self.strides
        self.to(device)
        for key in self.inputs:
            graph.graph.output.append(onnx.helper.make_tensor_value_info(key, onnx.TensorProto.FLOAT, None))
        self.frozen = session(graph)

    def features(self, image):
        return self.frozen.run(self.inputs, {"images": image})

    def forward(self, features):
        outputs = []
        for layer, batch in zip(self.heads, zip(*features)):
            x = torch.from_numpy(np.concatenate(batch)).to(self.device).flatten(2).transpose(1, 2)
            outputs.append(layer(x))
        dist = torch.cat(outputs[::2], 1)
        if dist.shape[-1] == 64:
            bins = torch.arange(16, dtype=dist.dtype, device=self.device)
            dist = dist.unflatten(-1, (4, 16)).softmax(-1) @ bins
        lo, hi = (dist * self.strides).chunk(2, -1)
        return torch.cat((self.centers - lo, self.centers + hi), -1), torch.cat(outputs[1::2], 1)

    @torch.no_grad()
    def export(self, names, dest, sample):
        graph = onnx.load(str(self.path), load_external_data=False)
        params = {p.name: p for p in graph.graph.initializer}
        for (w, b), layer in zip(self.keys, self.heads):
            for key, value in ((w, layer.weight[:, :, None, None]), (b, layer.bias)):
                # Retain internal channel widths and expose the selected classes in dataset order.
                array = numpy_helper.to_array(params[key]).copy()
                array[:len(value)] = value.cpu().numpy()
                params[key].CopyFrom(numpy_helper.from_array(array, key))
        end = numpy_helper.to_array(params["adapt_scoresst"]) + len(names)
        params["adapt_scoresen"].CopyFrom(numpy_helper.from_array(end, "adapt_scoresen"))
        graph.graph.output[0].type.tensor_type.shape.dim[1].dim_value = len(names) + 4
        del graph.graph.value_info[:]
        props = {x.key: x.value for x in graph.metadata_props}
        props.update(names=str(dict(enumerate(names))), task="detect", source="kyeeai",
                     description="kyeeai detection head fine-tune", imgsz=str(list(self.size[::-1])))
        onnx.helper.set_model_props(graph, props)
        onnx.checker.check_model(graph)
        boxes, logits = self([self.features(sample)])
        low, high = boxes.chunk(2, -1)
        expected = torch.cat(((low + high) / 2, high - low, logits.sigmoid()), -1)
        actual = session(graph).run(None, {"images": sample})[0].transpose(0, 2, 1)
        np.testing.assert_allclose(actual, expected.cpu().numpy(), rtol=1e-4, atol=.01, equal_nan=False)
        onnx.save(graph, str(dest))


def loss(boxes, logits, gt, centers):
    target = torch.zeros_like(logits)
    reg = logits.new_zeros(())
    with torch.no_grad():
        if len(gt):
            truth, label = gt[:, 1:], gt[:, 0].long()
            iou = box_iou(truth, boxes)
            mid = (truth[:, :2] + truth[:, 2:]) / 2
            distance = ((centers - mid[:, None]) / (truth[:, None, 2:] - truth[:, None, :2]).clamp(min=4)).abs()
            cost = 3 * (1 - iou) - .35 * F.logsigmoid(logits[:, label].T)
            cost += distance.sum(-1) + 5 * (distance.amax(-1) > .6)
            r, c = linear_sum_assignment(cost.cpu().numpy())
            target[c, label[r]] = .55 + .45 * iou[r, c]
    if len(gt):
        chosen = boxes[c]
        reg = (1 - box_iou(truth[r], chosen).diag()).sum() + (chosen - truth[r]).abs().sum() / 128
    cls = F.binary_cross_entropy_with_logits(logits, target, reduction="none")
    cls = torch.where(target > 0, cls, .35 * logits.sigmoid().square() * cls)
    return torch.stack((cls.sum(), reg)) / max(1, len(gt))


def samples(folder, split):
    paths = sorted(p for p in (folder / "images" / split).rglob("*")
                   if p.suffix.lower() in IMG_EXTENSIONS and p.is_file())
    if not paths:
        raise ValueError(f"数据集缺少 images/{split} 图片")
    return [(p, folder / "labels" / split / p.relative_to(folder / "images" / split).with_suffix(".txt"))
            for p in paths]


def load_sample(pair, size, count, device, flip=False):
    path, label = pair
    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f"图片无法解码 {path.name}")
    width, height = size
    h, w = img.shape[:2]
    scale = min(width / w, height / h)
    nw, nh = max(1, round(scale*w)), max(1, round(scale*h))
    x, y = (width-nw)//2, (height-nh)//2
    pixels = np.full((height, width, 3), 114, np.uint8)
    pixels[y:y+nh, x:x+nw] = cv2.resize(img, (nw, nh))
    rows = []
    if label.is_file():
        for line in label.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            cls, cx, cy, bw, bh = map(float, line.split())
            if not (cls.is_integer() and 0 <= cls < count and 0 <= cx <= 1 and 0 <= cy <= 1
                    and 0 < bw <= 1 and 0 < bh <= 1):
                raise ValueError(f"请检查标注类别和坐标 {label.name}")
            rows.append([cls, x+(cx-bw/2)*nw, y+(cy-bh/2)*nh, x+(cx+bw/2)*nw, y+(cy+bh/2)*nh])
    gt = torch.tensor(rows, device=device, dtype=torch.float32).reshape(-1, 5)
    if flip:
        pixels = pixels[:, ::-1]
        gt[:, [1, 3]] = width - gt[:, [3, 1]]
    return pixels[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255, gt


@torch.no_grad()
def evaluate(model, pairs, names, check=lambda: None):
    from ultralytics.utils.metrics import ap_per_class

    stats = []
    for pair in pairs:
        check()
        image, gt = load_sample(pair, model.size, len(names), model.device)
        boxes, logits = model([model.features(image)])
        score, cls = logits[0].sigmoid().max(-1)
        boxes = boxes[0]
        mask = (score >= .001) & (boxes[:, 2:] > boxes[:, :2]).all(-1)
        boxes, score, cls = boxes[mask], score[mask], cls[mask]
        keep = batched_nms(boxes, score, cls, .5)[:300]
        matches = np.zeros((len(keep), 10), dtype=bool)
        if len(gt) and len(keep):
            overlap = box_iou(boxes[keep], gt[:, 1:]) * (cls[keep, None] == gt[:, 0])
            iou = overlap.cpu().numpy()
            for k in range(10):
                available = iou.copy()
                for i, row in enumerate(available):
                    j = row.argmax()
                    if row[j] >= .5 + .05*k:
                        matches[i, k] = True
                        available[:, j] = 0
        stats.append((matches, score[keep].cpu().numpy(), cls[keep].cpu().numpy(), gt[:, 0].cpu().numpy()))
    tp, conf, pred, target = [np.concatenate(values) for values in zip(*stats)]
    if not len(target):
        raise ValueError("验证集没有有效检测框，请检查标注")
    precision = recall = ap50 = ap = 0.
    if tp.any():
        _, _, p, r, _, aps, *_ = ap_per_class(tp, conf, pred, target)
        precision, recall, ap50, ap = map(float, (p.mean(), r.mean(), aps[:, 0].mean(), aps.mean()))
    return {"metrics/precision(B)": precision, "metrics/recall(B)": recall,
            "metrics/mAP50(B)": ap50, "metrics/mAP50-95(B)": ap}


def device_for(name):
    if name.isdigit():
        name = "cuda:" + name
    if name.startswith("cuda") and not torch.cuda.is_available():
        raise ValueError("CUDA 不可用，请检查 GPU 环境或选择 CPU")
    return torch.device(name)


def fit(base, folder, run, dest, hp, check, progress, log, *, loss_fn=loss, on_start=None):
    names, channels = hp["classes"], hp["channelMap"]
    device = device_for(hp["device"])
    train, val = samples(folder, "train"), samples(folder, "val")
    model = Detector(base, channels, device)
    if model.size != (hp["imgsz"], hp["height"]):
        raise ValueError("模型分辨率与任务记录不一致")
    log(f"kyeeai 检测头微调 · 特征提取 ORT CPU · 训练 {device} · {model.size} · 类别 {names} · 通道 {channels}")
    optimizer = torch.optim.AdamW([
        dict(params=model.heads[::2].parameters(), lr=hp["box_lr"]),
        dict(params=model.heads[1::2].parameters(), lr=hp["lr0"]),
    ], weight_decay=.002)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=hp["epochs"], eta_min=.00002)
    checkpoint = run / "weights" / "last.pt"
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    completed = hp.get("resumeEpoch", 0)
    best, best_epoch = -1, 0
    if completed:
        state = torch.load(checkpoint, map_location="cpu", weights_only=True)
        if state["epoch"] != completed or state["names"] != names or state["channels"] != channels:
            raise ValueError("检测头断点与任务记录不一致，已停止续训")
        model.load_state_dict(state["weights"])
        optimizer.load_state_dict(state["optimizer"])
        schedule.load_state_dict(state["schedule"])
        best, best_epoch, best_weights = state["best"], state["best_epoch"], state["best_weights"]
    if on_start:
        on_start(device)
    for epoch in range(completed + 1, hp["epochs"] + 1):
        rng = random.Random(124 + epoch)
        order = rng.sample(train, len(train))
        losses, positives = [], 0
        for start in range(0, len(order), hp["batch"]):
            check()
            features, targets = [], []
            for pair in order[start:start+hp["batch"]]:
                image, gt = load_sample(pair, model.size, len(names), device, rng.random() < .5)
                features.append(model.features(image))
                targets.append(gt)
                positives += len(gt)
            optimizer.zero_grad(set_to_none=True)
            boxes, logits = model(features)
            terms = torch.stack([loss_fn(b, c, t, model.centers) for b, c, t in zip(boxes, logits, targets)]).mean(0)
            objective = terms[0] + .6*terms[1]
            if not torch.isfinite(objective):
                raise ValueError("检测头损失异常，请检查标注")
            objective.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 8, error_if_nonfinite=True)
            optimizer.step()
            losses.append(terms.detach().cpu().numpy())
        if not positives:
            raise ValueError("训练集没有有效检测框，请检查标注")
        schedule.step()
        metrics = evaluate(model, val, names, check)
        score = .7*metrics["metrics/mAP50(B)"] + .3*metrics["metrics/mAP50-95(B)"]
        if score > best:
            best, best_epoch = score, epoch
            best_weights = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        cls, box = np.mean(losses, axis=0)
        row = {"epoch": epoch, "train/cls_loss": float(cls), "train/box_loss": float(box), **metrics}
        torch.save(dict(epoch=epoch, weights=model.state_dict(), names=names, channels=channels,
                        best=best, best_epoch=best_epoch, best_weights=best_weights,
                        optimizer=optimizer.state_dict(), schedule=schedule.state_dict()), checkpoint.with_suffix(".tmp"))
        checkpoint.with_suffix(".tmp").replace(checkpoint)
        with (run / "results.csv").open("w" if epoch == 1 else "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(row))
            if epoch == 1:
                writer.writeheader()
            writer.writerow(row)
        progress(epoch, best_epoch)
        log(f"Epoch {epoch}/{hp['epochs']} mAP50={metrics['metrics/mAP50(B)']:.4f} 最佳轮次 {best_epoch}")
        if hp["patience"] and epoch - best_epoch >= hp["patience"]:
            break
    check()
    model.load_state_dict(best_weights)
    image, _ = load_sample(val[0], model.size, len(names), device)
    model.export(names, dest, image)
    log(f"检测头最佳轮次 {best_epoch}，ONNX 推理数值核验通过")
