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
    assert client.get(URL).json['data']['rows'][0]['warning'] == '待重新统计'
    entry = dict(stamp=ki._stamp(path), key='one', sha='exact', info=dict(paramCount=1234, input='640 × 640'))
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
    assert row['warning'] == '待重新统计' and 'paramCount' not in row
    monkeypatch.setattr('security.has_perm', lambda *a: False)
    assert client.get(URL).status_code == 403


def test_pt_requires_approval(tmp_path):
    with pytest.raises(ValueError, match='Unapproved'):
        ki.inspect_pt(tmp_path / 'untrusted.pt', 'unknown', set())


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
