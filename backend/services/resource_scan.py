"""One-shot restricted-format inspector. Never import an uploaded module or run inference."""
import json
import pickletools
import sys
import zipfile
from pathlib import Path


def check(ok, message):
    if not ok:
        raise ValueError(message)


def pt(path):
    # Parse data-only checkpoints as instructions, without deserializing the pickle.
    with zipfile.ZipFile(path) as z:
        items = z.infolist()
        check(0 < len(items) <= 12000 and sum(i.file_size for i in items) <= 512 << 20, "PT 归档过大")
        paths = {i.filename for i in items}
        check(len(paths) == len(items), "PT 重复文件名")
        roots = {n.partition("/")[0] for n in paths}
        check(len(roots) == 1 and roots.isdisjoint({"", ".", ".."}), "PT 目录无效")
        root = roots.pop() + "/"
        allowed = {"data.pkl", "byteorder", "version", ".data/serialization_id", ".format_version", ".storage_alignment"}
        for item in items:
            name = item.filename[len(root):]
            check(not item.flag_bits & 1 and (name in allowed or
                  (name.startswith("data/") and name[5:].isdecimal())), "仅支持纯张量 PT，拒绝脚本或额外文件")
        check(root+"data.pkl" in paths and root+"version" in paths and
              z.getinfo(root+"data.pkl").file_size <= 8 << 20, "PT 元数据异常")
        types = {"torch " + name + "Storage" for name in
                 ("Float", "Double", "Half", "Long", "Int", "Short", "Byte", "Bool", "BFloat16", "Char")}
        permitted = types | {"collections OrderedDict", "torch._utils _rebuild_tensor_v2", "torch._utils _rebuild_tensor"}
        opcodes = set(("PROTO EMPTY_DICT EMPTY_TUPLE BINPUT LONG_BINPUT TUPLE TUPLE1 TUPLE2 TUPLE3 "
                       "MARK BINUNICODE BINPERSID BININT BININT1 BININT2 BINGET LONG_BINGET "
                       "NEWFALSE NEWTRUE REDUCE SETITEM SETITEMS STOP BUILD NONE EMPTY_LIST APPENDS APPEND GLOBAL").split())
        buf = z.read(root+"data.pkl")
        globals_seen = set()
        for n, (op, arg, pos) in enumerate(pickletools.genops(buf)):
            check(n < 500000 and op.name in opcodes, "PT 指令不在允许范围内")
            if op.name == "GLOBAL":
                check(arg in permitted, "包含非张量对象，需导出纯权重或 ONNX")
                globals_seen.add(arg)
        check(pos == len(buf)-1 and globals_seen & types and any("rebuild_tensor" in k for k in globals_seen),
              "缺少有效张量定义")
        count = sum(n.startswith(root+"data/") for n in paths)
        check(count and z.testzip() is None, "PT 数据区不完整")
        return dict(format="PT", storages=count, mode="张量归档静态检查，未执行反序列化")


def onnx_file(path):
    import onnx
    from onnx import AttributeProto as A
    model = onnx.load(str(path), load_external_data=False)
    graph = model.graph
    check(not model.functions and not model.training_info and not graph.sparse_initializer and
          all(x.domain in ("", "ai.onnx") for x in model.opset_import), "拒绝外部域、函数和训练图")
    check(graph.input and graph.output and 0 < len(graph.node) <= 12000, "ONNX 图规模或输入输出异常")
    ops = set(("Conv ConvTranspose Relu LeakyRelu Sigmoid Add Div Sub Mul Pow Clip Exp Log Sqrt "
               "Concat Split Slice Constant Shape Reshape Gather Transpose MaxPool AveragePool Resize "
               "GlobalAveragePool Gemm MatMul BatchNormalization Identity Softmax Squeeze Unsqueeze "
               "Flatten Cast Pad Max Min ReduceMax ReduceMean ReduceSum Where Equal Greater Less "
               "Tanh Erf HardSigmoid HardSwish ArgMax Expand Tile NonMaxSuppression").split())
    tensors = list(graph.initializer)
    for node in graph.node:
        check(node.domain in ("", "ai.onnx") and node.op_type in ops, "算子不在允许范围内")
        for attr in node.attribute:
            check(attr.type in (A.FLOAT, A.INT, A.STRING, A.TENSOR, A.FLOATS, A.INTS, A.STRINGS), "拒绝子图和外部引用")
            if attr.type == A.TENSOR:
                tensors.append(attr.t)
    import math
    total = 0
    for tensor in tensors:
        check(not tensor.external_data and not tensor.data_location and len(tensor.dims) <= 12
              and all(0 <= x <= 100000000 for x in tensor.dims), "不允许外部权重或异常维度")
        total += math.prod(tensor.dims)
    check(total <= 140000000, "张量规模过大")
    onnx.checker.check_model(model)
    return dict(format="ONNX", nodes=len(graph.node), operators=sorted({node.op_type for node in graph.node}),
                mode="标准域、算子、张量和计算图检查")


if __name__ == "__main__":
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (18, 20))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    path = Path(sys.argv[1])
    try:
        report = pt(path) if path.suffix == ".pt" else onnx_file(path)
        print(json.dumps(dict(ok=True, **report)))
    except Exception as exc:
        reason = str(exc) if type(exc) is ValueError and str(exc)[:1] and not str(exc).isascii() else "格式无效或隔离检查未通过"
        print(json.dumps(dict(ok=False, reason=reason[:100])))
