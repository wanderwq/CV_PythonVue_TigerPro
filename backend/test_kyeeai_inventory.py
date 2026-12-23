import json

import pytest

from extensions import db
from models import AiModel
from models.training import TrainingJob
from services import kyeeai_inventory as ki
from test_project_workspace import workspace  # noqa: F401

URL = '/api/ai/model/kyeeai-parameters'


def test_inventory_scope_and_invalidation(workspace, monkeypatch):
    client, folder, _ = workspace
    root = folder.parents[2]
    path = root / 'models' / 'one.onnx'
    path.parent.mkdir()
    path.write_bytes(b'fixture')
    model = AiModel(model_key='one', model_name='一', file_path='models/one.onnx', source_url=' KYEEAI ')
    disabled = AiModel(model_key='two', model_name='二', status='1', source_url='kyeeai', file_path='../escape.pt')
    other = AiModel(model_key='other', model_name='其他', source_url='other')
    db.session.add_all([model, disabled, other])
    db.session.flush()
    job = TrainingJob(job_name='任务', output_model_id=model.id, dataset_id=1, status='done')
    job.set_hyperparams(dict(batch=4, privateOption='hidden'))
    db.session.add(job)
    db.session.commit()
    assert client.get(URL).json['data']['rows'][0]['warning'] == '等待自动统计'
    entry = dict(stamp=ki._stamp(path), key='one', path=model.file_path, sha='exact', info=dict(paramCount=1234, input='640 × 640'))
    ki.index_path().parent.mkdir(exist_ok=True)
    ki.index_path().write_text(json.dumps(dict(models={str(model.id): entry})))
    r, archived = client.get(URL).json['data']['rows']
    assert r['paramCount'] == 1234 and r['training']['parameters'] == {'batch': 4}
    assert 'filePath' not in r and 'sha' not in r
    assert archived['status'] == '1' and archived['warning'] == '权重缺失'
    assert not client.get(URL, query_string=dict(id=other.id)).json['data']['rows']
    assert client.get(URL + '?id=x').status_code == 400
    versions = [dict(modelId=model.id, sha256=sha) for sha in ('exact', 'different')]
    ki.attach_parameters(dict(versions=versions))
    assert versions[0]['weightParameters']['paramCount'] == 1234
    assert 'weightParameters' not in versions[1]
    monkeypatch.setattr('security.has_perm', lambda u, p: p == 'ai:model:query')
    assert 'training' not in client.get(URL).json['data']['rows'][0]
    path.write_bytes(b'changed file')
    row, = client.get(URL, query_string=dict(id=model.id)).json['data']['rows']
    assert row['warning'] == '等待自动统计' and 'paramCount' not in row
    monkeypatch.setattr('security.has_perm', lambda *a: False)
    assert client.get(URL).status_code == 403


def test_onnx_shape_and_count(tmp_path):
    onnx = pytest.importorskip('onnx')
    h = onnx.helper
    t = onnx.TensorProto.FLOAT
    model = h.make_model(h.make_graph([], 'sample',
        [h.make_tensor_value_info('images', t, [1, 3, 224, 416])],
        [h.make_tensor_value_info('output', t, [1, 6, 22])],
        [h.make_tensor('weights', t, [2, 3], [0.] * 6), h.make_tensor('bias', t, [2], [1., 1.])]))
    h.set_model_props(model, dict(names="{1: '猫', 0: '狗'}"))
    p = tmp_path / 'test.onnx'
    onnx.save(model, p)
    row = ki.inspect_onnx(p, 'not-original', 'bm-coal-other')
    assert row['paramCount'] == 8 and row['names'] == ['狗', '猫']
    assert row['input'] == '416 × 224' and row['outputShapes'] == [[1, 6, 22]]


def test_incremental_refresh_and_recovery(workspace, monkeypatch):
    client, folder, _ = workspace
    weights = folder.parents[2] / 'models'
    weights.mkdir()
    path = weights / 'good.onnx'
    path.write_bytes(b'10')
    broken = weights / 'bad.onnx'
    broken.write_bytes(b'not ready')
    model = AiModel(model_key='good', model_name='good', source_url='kyeeai', file_path='models/good.onnx')
    bad = AiModel(model_key='bad', model_name='bad', source_url='kyeeai', file_path='models/bad.onnx')
    calls = []

    def inspect(p, sha, key):
        calls.append(key)
        return dict(paramCount=int(p.read_bytes()), input='640 × 640')

    monkeypatch.setattr(ki, 'inspect_onnx', inspect)
    assert ki.build() == 0
    db.session.add_all([model, bad])
    db.session.commit()
    assert ki.build() == 2
    first, second = client.get(URL).json['data']['rows']
    assert first['paramCount'] == 10 and '解析失败' in second['warning']
    assert 'paramCount' not in second
    assert 'weightParameters' not in ki.attach_parameters(
        dict(versions=[dict(modelId=bad.id, sha256='missing')]))['versions'][0]
    stat = ki.index_path().stat()
    assert ki.build() == 0 and calls == ['good', 'bad']
    assert ki.index_path().stat().st_mtime_ns == stat.st_mtime_ns
    with monkeypatch.context() as retry:
        future = ki.time.time() + 301
        retry.setattr(ki.time, 'time', lambda: future)
        assert ki.build() == 1 and calls == ['good', 'bad', 'bad']
    fix = weights / 'fix.onnx'
    fix.write_bytes(b'20')
    fix.replace(broken)
    assert ki.build() == 1 and calls == ['good', 'bad', 'bad', 'bad']
    assert ki.inventory(bad.id)['rows'][0]['paramCount'] == 20
    # An in-place, same-length rewrite with the same model ID is a new artifact.
    before = ki._stamp(path)
    path.write_bytes(b'30')
    if ki._stamp(path) == before:
        import os
        os.utime(path, ns=(before[3], before[3] + 10**9))
    assert 'paramCount' not in ki.inventory(model.id)['rows'][0]
    assert ki.build() == 1 and calls[-1] == 'good'
    assert ki.inventory(model.id)['rows'][0]['paramCount'] == 30
    model.file_path = bad.file_path
    db.session.commit()
    assert ki.build() == 1 and ki.inventory(model.id)['rows'][0]['paramCount'] == 20
    bad.source_url = 'other'
    db.session.commit()
    assert ki.build() == 1 and str(bad.id) not in ki.read_index()['models']
    broken.unlink()
    assert ki.build() == 1 and ki.read_index()['models'] == {}
    assert ki.inventory()['rows'][0]['warning'] == '权重缺失'
    db.session.delete(model)
    db.session.commit()
    assert not ki.inventory()['rows']


def test_changed_during_scan_is_not_published(workspace, monkeypatch):
    _, folder, _ = workspace
    path = folder.parents[2] / 'models' / 'race.onnx'
    path.parent.mkdir()
    path.write_bytes(b'old')
    db.session.add(AiModel(model_key='race', model_name='race', source_url='kyeeai', file_path='models/race.onnx'))
    db.session.commit()

    def replace(*args):
        path.write_bytes(b'new weight')
        return dict(paramCount=11)

    monkeypatch.setattr(ki, 'inspect_onnx', replace)
    ki.build()
    assert not ki.read_index()['models']
    assert ki.inventory()['rows'][0]['warning'] == '等待自动统计'
    monkeypatch.setattr(ki, 'inspect_onnx', lambda *args: dict(paramCount=22))
    assert ki.build() == 1 and ki.inventory()['rows'][0]['paramCount'] == 22


def test_checkpoint_never_executes_reducers(tmp_path):
    import pickle
    import zipfile

    marker = tmp_path / 'executed'

    class Unexpected:
        def __reduce__(self):
            return (open, (str(marker), 'w'))

    path = tmp_path / 'unsafe.pt'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('archive/data.pkl', pickle.dumps({'model': Unexpected()}))
    with pytest.raises((ValueError, KeyError)):
        ki.inspect_pt(path)
    assert not marker.exists()


@pytest.mark.parametrize('protocol', [2, 4])
def test_static_pt_counts_parameters_once_and_excludes_buffers(tmp_path, protocol):
    torch = pytest.importorskip('torch')
    shared = torch.nn.Linear(4, 2)
    net = torch.nn.Sequential(shared, shared, torch.nn.BatchNorm1d(2)).half()
    net.names = {0: 'helmet'}
    path = tmp_path / 'weights.pt'
    torch.save(dict(model=net, train_args=dict(imgsz=[320, 640])), path, pickle_protocol=protocol)
    row = ki.inspect_pt(path)
    assert row['paramCount'] == sum(p.numel() for p in net.parameters()) == 14
    assert row['dtype'] == 'FLOAT16' and row['input'] == '640 × 320'
