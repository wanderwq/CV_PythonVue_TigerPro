"""On identical held-out images, check PT export parity and score ONNX detections."""
import ast
import platform

from services import releases as rel
from services.edge_preview import exchange


def comparable(plan):
    return rel.fingerprint(dict(data=plan["data"]["digest"], labels=plan["data"]["classes"],
                                split="val", size=640, decoder="yolo11-xywh", nms=plan["iou"],
                                confidence=plan["confidence"], ap="101-point@.5/.001"))


def summarize(items, total, confidence):
    """Score-ordered (confidence, matched) pairs, each ground truth matched once."""
    detected=sum(score>=confidence for score,_ in items)
    if not total:
        return dict(objects=0, ap=None, recall=None, precision=None if not detected else 0, f1=None, falsePositive=detected, missed=0)
    tp = selected = 0
    envelope = [0.] * 101
    for i, (score, matched) in enumerate(sorted(items, key=lambda x: -x[0]), 1):
        if matched:
            tp += 1
            selected += int(score >= confidence)
            k = tp * 100 // total
            envelope[k] = max(envelope[k], tp / i)
    for k in range(99, -1, -1):
        envelope[k] = max(envelope[k], envelope[k+1])
    return dict(objects=total, ap=sum(envelope)/101, recall=selected/total, precision=selected/detected if detected else 0,
                f1=2*selected/(total+detected), falsePositive=detected-selected, missed=total-selected)


def evaluate(model, file, folder, plan):
    import cv2
    import numpy as np
    import onnxruntime as ort
    import torch
    import torchvision
    import ultralytics
    from ultralytics.data.augment import LetterBox

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    session = ort.InferenceSession(str(file), opts, providers=["CPUExecutionProvider"])
    inp, = session.get_inputs()
    out, = session.get_outputs()
    labels = plan["data"]["classes"]
    names = ast.literal_eval(session.get_modelmeta().custom_metadata_map["names"])
    if names != dict(enumerate(labels)) or inp.shape != [1,3,640,640] or inp.type != "tensor(float)" or (
            out.shape != [1,4+len(labels),8400] or out.type != "tensor(float)"):
        raise ValueError("导出模型输入、标签或输出不一致")
    predictions = [[] for _ in labels]
    counts = [0] * len(labels)
    images = sorted(f for f in (folder/"images/val").iterdir() if f.is_file())
    digest = rel.sha(file)
    if not images:
        raise ValueError("验证集为空")
    for idx, path in enumerate(images):
        frame = cv2.imread(str(path))
        h, w = frame.shape[:2]
        scale = min(640/h, 640/w)
        pad = [(640-round(w*scale))//2, (640-round(h*scale))//2]
        rgb = LetterBox((640,640))(image=frame)[:,:,::-1]
        batch = np.ascontiguousarray(rgb.transpose(2,0,1)[None], dtype=np.float32)/255.
        raw, = session.run(None, {inp.name:batch})
        if not np.isfinite(raw).all() or raw[:,4:].min() < 0 or raw[:,4:].max() > 1:
            raise ValueError("输出含异常值")
        values = torch.from_numpy(raw[0].T.copy())
        boxes = torchvision.ops.box_convert(values[:,:4], "cxcywh", "xyxy")
        scores, categories = values[:,4:].max(1)
        if idx == 0:
            with torch.no_grad():
                ref = model.model.eval()(torch.from_numpy(batch))[0].numpy()
            if not np.allclose(ref, raw, atol=.002, rtol=.0001):
                raise ValueError("PT 与 ONNX 抽样输出不一致")
            best = int(scores.argmax())
            sample = exchange(dict(Chip="BM1684X", Precision="FP16", Decoder="yolo11-xywh",
                                   Dataset=plan["data"]["digest"], Model=digest, Labels=labels,
                                   Input=inp.shape, Output=out.shape, Column=values[best].tolist(),
                                   Confidence=plan["confidence"], IoU=plan["iou"]), endpoint="/v4/build-check")
            if sample["label"] != labels[int(categories[best])] or not np.allclose(sample["box"],boxes[best],atol=.0001):
                raise ValueError("边缘解码结果不一致")
            diff = float(np.max(np.abs(ref-raw)))
        candidates = torch.where(scores >= .001)[0]
        keep = candidates[torchvision.ops.batched_nms(boxes[candidates], scores[candidates],
                                                       categories[candidates], plan["iou"])[:300]]
        truth = [[] for _ in labels]
        for line in (folder/"labels/val"/(path.stem+".txt")).read_text(encoding="utf-8-sig").splitlines():
            if line.strip():
                c,x,y,bw,bh = map(float, line.split())
                counts[int(c)] += 1
                truth[int(c)].append([x*w*scale+pad[0],y*h*scale+pad[1],bw*w*scale,bh*h*scale])
        for j in keep:
            c = int(categories[j])
            matched = False
            if truth[c]:
                targets = torchvision.ops.box_convert(torch.tensor(truth[c]), "cxcywh","xyxy")
                iou, at = torchvision.ops.box_iou(boxes[j][None], targets)[0].max(0)
                if iou >= .5:
                    truth[c].pop(int(at))
                    matched = True
            predictions[c].append((float(scores[j]),matched))
    metrics = [summarize(p, n, plan["confidence"]) for p,n in zip(predictions,counts)]
    aps = [m["ap"] for m in metrics if m["objects"]]
    return dict(onnx=digest, input=inp.shape, output=out.shape, decoder="yolo11-xywh", sample=sample,
                maxAbsDiff=diff, split="val", images=len(images), perClass=metrics,
                map50=sum(aps)/len(aps) if aps else None, comparison=comparable(plan),
                runtime=dict(python=platform.python_version(), torch=str(torch.__version__),
                             ultralytics=ultralytics.__version__, ort=ort.__version__, cpu=platform.machine()))
