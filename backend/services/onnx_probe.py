"""Run only as a short-lived, CPU-only child of the network-isolated worker."""
import ast
import json
from pathlib import Path
import resource
import sys


def probe(path, export=None):
    from resource_scan import onnx_file
    import numpy as np
    import onnxruntime as ort
    onnx_file(path)
    evidence = {}
    if export is not None:
        import hashlib
        from edge_grid import convert
        data = path.read_bytes()
        adapted = convert(data)
        export.write_bytes(adapted)
        onnx_file(export)
        evidence = dict(grid="se7-square-v1", sourceHash=hashlib.sha256(data).hexdigest(),
                        compileHash=hashlib.sha256(adapted).hexdigest())
        path = export
    options=ort.SessionOptions()
    options.intra_op_num_threads=options.inter_op_num_threads=1
    options.graph_optimization_level=ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    session=ort.InferenceSession(str(path),options,providers=["CPUExecutionProvider"])
    x,=session.get_inputs()
    y,=session.get_outputs()
    raw=session.get_modelmeta().custom_metadata_map.get("names","")
    if not raw or len(raw)>16384:
        raise ValueError("需要类别元数据")
    names=ast.literal_eval(raw)
    if not isinstance(names,dict) or not 1<=len(names)<=256 or set(names)!=set(range(len(names))):
        raise ValueError("标签序号无效")
    labels=[names[i] for i in range(len(names))]
    if any(type(v)!=str or not v.strip() or not v.isprintable() or len(v)>100 for v in labels) or len(set(labels))!=len(labels):
        raise ValueError("标签无效")
    if x.shape!=[1,3,640,640] or y.shape!=[1,4+len(labels),8400] or x.type!=y.type or x.type!="tensor(float)":
        raise ValueError("张量形状或类型不符")
    result,=session.run(None,{x.name:np.zeros(x.shape,dtype=np.float32)})
    if not np.isfinite(result).all() or result[:,4:].min()<0 or result[:,4:].max()>1:
        raise ValueError("检测输出无效")
    return dict(classes=labels,input=x.shape,output=y.shape,decoder="yolo11-xywh",runtime=dict(ort=ort.__version__),**evidence)


if __name__=="__main__":
    resource.setrlimit(resource.RLIMIT_AS,(3<<30,3<<30))
    resource.setrlimit(resource.RLIMIT_CPU,(25,30))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    print(json.dumps(probe(*map(Path, sys.argv[1:]))))
