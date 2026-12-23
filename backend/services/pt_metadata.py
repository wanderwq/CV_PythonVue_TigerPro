"""Static metadata for torch.save ZIP checkpoints containing Ultralytics modules.

Only interpret containers and tensor shapes. Never resolve pickle globals, invoke
reducers, unpickle objects or read the tensor payloads of uploaded files.
"""
import math
import pickletools
from dataclasses import dataclass
from zipfile import ZipFile


@dataclass
class _Tensor:
    shape: tuple
    dtype: str


def _reduce(name, args):
    if name == "collections OrderedDict":
        return {}
    if name in ("torch._utils _rebuild_tensor_v2", "torch._utils _rebuild_tensor"):
        storage, _, shape = args[:3]
        if not isinstance(shape, tuple) or len(shape) > 32 or not all(
                type(n) is int and 0 <= n <= 2**31 for n in shape):
            raise ValueError("Invalid tensor shape")
        return _Tensor(shape, storage)
    if name in ("torch._utils _rebuild_parameter", "torch._utils _rebuild_parameter_with_state"):
        return args[0]
    return None  # Metadata such as hooks and sets has no bearing on parameter counts.


def _containers(blob):
    stack, marks, memo = [], [], {}
    for i, (op, arg, _) in enumerate(pickletools.genops(blob)):
        if i > 500_000:
            raise ValueError("Checkpoint metadata too complex")
        code = op.name
        if code in ("PROTO", "FRAME"):
            continue
        if code == "STOP":
            if len(stack) != 1 or marks or not isinstance(stack[0], dict):
                raise ValueError("Invalid checkpoint root")
            return stack[0]
        if code == "MARK":
            marks.append(len(stack))
        elif code in ("BININT", "BININT1", "BININT2", "LONG1", "BINFLOAT", "BINUNICODE",
                      "SHORT_BINUNICODE", "GLOBAL", "NONE", "BINBYTES", "SHORT_BINBYTES"):
            stack.append(arg)
        elif code in ("NEWFALSE", "NEWTRUE"):
            stack.append(code == "NEWTRUE")
        elif code == "STACK_GLOBAL":
            stack[-2:] = [" ".join(stack[-2:])]
        elif code == "EMPTY_DICT":
            stack.append({})
        elif code in ("EMPTY_LIST", "EMPTY_SET"):
            stack.append([])
        elif code == "EMPTY_TUPLE":
            stack.append(())
        elif code in ("BINPUT", "LONG_BINPUT", "MEMOIZE"):
            memo[len(memo) if code == "MEMOIZE" else arg] = stack[-1]
        elif code in ("BINGET", "LONG_BINGET"):
            stack.append(memo[arg])
        elif code in ("TUPLE1", "TUPLE2", "TUPLE3"):
            n = int(code[-1])
            stack[-n:] = [tuple(stack[-n:])]
        elif code in ("SETITEMS", "APPENDS", "ADDITEMS", "TUPLE"):
            start = marks.pop()
            items = stack[start:]
            del stack[start:]
            if code == "TUPLE":
                stack.append(tuple(items))
            elif code in ("APPENDS", "ADDITEMS"):
                stack[-1].extend(items)
            else:
                stack[-1].update(zip(items[::2], items[1::2]))
        elif code == "APPEND":
            stack[-2].append(stack[-1])
            stack.pop()
        elif code == "SETITEM":
            stack[-3][stack[-2]] = stack[-1]
            del stack[-2:]
        elif code == "BINPERSID":
            storage = stack.pop()
            stack.append({"torch HalfStorage": "FLOAT16", "torch FloatStorage": "FLOAT32",
                          "torch BFloat16Storage": "BFLOAT16", "torch DoubleStorage": "FLOAT64"
                          }.get(storage[1], "UNKNOWN"))
        elif code == "NEWOBJ":
            stack[-2:] = [{}]
        elif code == "BUILD":
            state = stack.pop()
            if isinstance(stack[-1], dict) and isinstance(state, dict):
                stack[-1].update(state)
        elif code == "REDUCE":
            stack[-2:] = [_reduce(*stack[-2:])]
        else:
            raise ValueError(f"Unsupported checkpoint opcode {code}")
    raise ValueError("Missing checkpoint root")


def inspect_pt(path):
    with ZipFile(path) as archive:
        record, = [f for f in archive.infolist() if f.filename.split("/")[-1] == "data.pkl"]
        if record.file_size > 8 * 1024**2:
            raise ValueError("Checkpoint metadata too large")
        checkpoint = _containers(archive.read(record))
    model = checkpoint.get("ema") or checkpoint.get("model") or checkpoint
    pending, modules, params = [model], set(), {}
    while pending:
        layer = pending.pop()
        if id(layer) in modules:
            continue
        modules.add(id(layer))
        pending.extend(v for v in layer["_modules"].values() if v is not None)
        for tensor in layer["_parameters"].values():
            if tensor is not None:
                if not isinstance(tensor, _Tensor):
                    raise ValueError("Unsupported parameter type")
                params[id(tensor)] = tensor
    count = sum(math.prod(p.shape) for p in params.values())
    if not 0 < count < 2**53:
        raise ValueError("Invalid parameter count")
    types = sorted({p.dtype for p in params.values()})
    size = (checkpoint.get("train_args") or model.get("args") or {}).get("imgsz")
    if isinstance(size, int):
        size = [size, size]
    if not (isinstance(size, (list, tuple)) and len(size) == 2
            and all(type(n) is int and n > 0 for n in size)):
        size = None
    return dict(paramCount=count, dtype=" / ".join(types), names=model.get("names", []), rawNames=[],
                input=" × ".join(map(str, size[::-1])) if size else None)
