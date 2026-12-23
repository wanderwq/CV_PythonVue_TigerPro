import json

import pytest

from industrial.evaluate import digest, metrics, verify


def test_unique_match_and_negative_control():
    box = [0, 0, 10, 10]
    det = dict(confidence=.9, bbox=box)
    stats = metrics([('a', [box], [det, det]), ('b', [], [det, det]),
                     ('c', [box], [dict(det, confidence=.23)])], 'test')
    assert (stats['TP'], stats['FP'], stats['FN']) == (1, 3, 1)
    assert stats['negative'] == stats['falseImages'] == 1
    assert stats['f1'] == pytest.approx(1/3)
    assert stats['mAP50'] == pytest.approx((51 + 50*.4)/101)


def test_iou_is_matched_independently_at_each_level():
    rows = [dict(confidence=.9, bbox=[0, 0, 6, 10]), dict(confidence=.8, bbox=[0, 0, 10, 10])]
    stats = metrics([('a', [[0, 0, 10, 10]], rows)], 'test')
    assert stats['mAP50'] == 1
    assert stats['mAP5095'] == pytest.approx(.65)


def test_empty_predictions_and_invalid_results():
    target = [[0, 0, 1, 1]]
    assert metrics([('a', target, [])], 'test')['mAP50'] == 0
    with pytest.raises(ValueError):
        metrics([('a', [], [])], 'test')
    with pytest.raises(ValueError):
        metrics([('a', target, [dict(confidence=float('nan'), bbox=target[0])])], 'test')


@pytest.mark.parametrize('fault', ['group', 'duplicate', 'tamper', 'extra', 'outside', 'missing'])
def test_split_integrity(tmp_path, fault):
    rows = []
    manifest = tmp_path / 'manifest.json'
    for split in ['train', 'val', 'test']:
        image = tmp_path / 'images' / split / 'camera.jpg'
        label = tmp_path / 'labels' / split / 'camera.txt'
        image.parent.mkdir(parents=True)
        label.parent.mkdir(parents=True)
        image.write_text(split)
        label.write_text('0 .5 .5 .4 .2')
        rows.append(dict(image=image.name, split=split, group=split, sha256=digest(image), label=digest(label)))
    manifest.write_text(json.dumps(rows))
    assert len(verify(tmp_path)['test']) == 1
    if fault == 'group':
        rows[-1]['group'] = 'train'
    elif fault == 'duplicate':
        image.write_text('train')
        rows[-1]['sha256'] = digest(image)
    elif fault == 'tamper':
        label.write_text('')
    elif fault == 'extra':
        (image.parent / 'other.png').write_text('untracked')
    elif fault == 'outside':
        label.write_text('0 .8 .9 .7 .4')
        rows[-1]['label'] = digest(label)
    else:
        rows.pop()
    manifest.write_text(json.dumps(rows))
    with pytest.raises(ValueError):
        verify(tmp_path)


def test_predictions_wholly_in_padding_are_removed():
    from industrial.evaluate import visible_predictions
    rows = [[2, 0, 5, 0, .01, 0], [0, 2, 1, 3, .88, 0]]
    assert list(visible_predictions(rows)) == [dict(bbox=[0, 2, 1, 3], confidence=.88)]
    with pytest.raises(ValueError):
        list(visible_predictions([[0, 0, float('nan'), 3, .8, 0]]))


@pytest.mark.parametrize('empty', [True, False])
def test_multi_anchor_loss(empty):
    torch = pytest.importorskip('torch')
    from industrial.finetune import multi_loss
    boxes = torch.tensor([[0., 0., 3., 3.], [0., 0., 4., 4.]], requires_grad=True)
    logits = torch.zeros((2, 1), requires_grad=True)
    truth = torch.tensor([[0., 0., 0., 3., 3.]])
    result = multi_loss(boxes, logits, truth[:0] if empty else truth, torch.ones((2, 2)))
    assert torch.isfinite(result).all()
    result.sum().backward()
    assert torch.isfinite(logits.grad).all()
    if empty:
        assert result[1].item() == 0
    else:
        assert torch.isfinite(boxes.grad).all() and (logits.grad < 0).all()
