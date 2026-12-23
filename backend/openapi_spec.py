"""OpenAPI 3.0 规范文档（静态生成，供 /openapi/v1/openapi.json 与 /docs）。"""

_SIGNATURE_HEADERS = [
    {
        "name": "X-Timestamp",
        "in": "header",
        "required": True,
        "description": "Current Unix timestamp in seconds.",
        "schema": {"type": "string", "pattern": "^[0-9]{10,12}$"},
    },
    {
        "name": "X-Nonce",
        "in": "header",
        "required": True,
        "description": "Unique 16-128 character request nonce; a replay returns 409.",
        "schema": {"type": "string", "minLength": 16, "maxLength": 128},
    },
    {
        "name": "X-Signature",
        "in": "header",
        "required": True,
        "description": (
            "Lowercase HMAC-SHA256 hex using the raw API key. Canonical text is "
            "METHOD\\nNORMALIZED_PATH\\nNORMALIZED_QUERY\\nTIMESTAMP\\nNONCE\\n"
            "CONTENT_TYPE\\nPAYLOAD_SHA256. Query pairs retain duplicates and are sorted "
            "by RFC3986-encoded name/value. GET/HEAD hash empty bytes. Multipart payload "
            "lines retain original part indexes/order: index:form:name=value or "
            "index:file:field:safe-filename:part-content-type:sha256(file-bytes). "
            "The multipart Content-Type is normalized without its boundary."
        ),
        "schema": {"type": "string", "pattern": "^(sha256=)?[0-9a-fA-F]{64}$"},
    },
]

_RATE_LIMIT_RESPONSE = {
    "description": "Shared QPS or daily quota exceeded",
    "headers": {
        "Retry-After": {
            "description": "Seconds until the client may retry with a new nonce.",
            "schema": {"type": "string"},
        },
    },
}


_VL_TOKEN = {"type": "string", "pattern": "^[a-f0-9]{32}$"}
_VL_ID = [{"in": "path", "name": "submission", "required": True, "schema": _VL_TOKEN}]
_VL_TASK = {"type": "object", "example": {"scenes": [{"code": "VL_HELMET_001"}], "logic": "OR"},
            "description": "从目录选 1–4 项 scenes，可附 params。也可用 extra 提问。roi 为千分制左上右下坐标。"}
_VL_OK = {"200": {"description": "成功。记录按 API Key 隔离，框坐标相对于分析区域，单位为千分之一。"},
          "403": {"description": "需显式授予相应 vl 权限，通配符无效"}}
_VL_PATHS = {
    "/vl/catalog": {"get": {"summary": "Qwen-VL 内置算法和可选参数 · vl:read", "responses": _VL_OK}},
    "/vl/preview": {"post": {
        "summary": "校验并预览任务，不调用云端 · vl:read",
        "requestBody": {"required": True, "content": {"application/json": {"schema": _VL_TASK}}},
        "responses": _VL_OK,
    }},
    "/vl/analyze": {"post": {
        "summary": "提交单帧进行云端分析 · vl:analyze",
        "description": "用户明确确认后再提交，增强与复核可能产生多次费用。超时先按 submissionId 查询，勿自动换号重试。",
        "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
            "type": "object", "required": ["submissionId", "task", "file", "confirm"],
            "properties": {
                "submissionId": _VL_TOKEN,
                "task": {"type": "string", "description": "预览接口的输入 JSON 字符串",
                         "example": '{"scenes":[{"code":"VL_HELMET_001"}]}'},
                "file": {"type": "string", "format": "binary", "description": "JPEG、PNG 或 WebP，最大 12 MiB"},
                "confirm": {"type": "string", "enum": ["yes"]},
            },
        }}}},
        "responses": {**_VL_OK, "409": {"description": "编号冲突、处理中或已失败，请查询原记录"}},
    }},
    "/vl/records": {"get": {
        "summary": "本密钥的分析记录 · vl:read",
        "parameters": [{"in": "query", "name": "before", "schema": {"type": "integer", "minimum": 1}}],
        "responses": _VL_OK,
    }},
    "/vl/records/{submission}": {"get": {
        "summary": "查询记录、结果与带框图 · vl:read", "parameters": _VL_ID, "responses": _VL_OK,
    }},
    "/vl/records/{submission}/review": {"put": {
        "summary": "提交人工复核 · vl:review", "parameters": _VL_ID,
        "requestBody": {"required": True, "content": {"application/json": {"schema": {
            "type": "object", "required": ["revision", "index", "decision", "confirm"],
            "properties": {
                "revision": {"type": "integer", "minimum": 1},
                "index": {"type": "integer", "minimum": 0, "description": "目标下标从 0 起，无目标时为 0"},
                "decision": {"type": "string", "enum": ["确认判断", "判断有误", "无法判断"]},
                "note": {"type": "string", "maxLength": 500}, "confirm": {"type": "boolean", "enum": [True]},
            },
        }}}},
        "responses": {**_VL_OK, "409": {"description": "版本已变化或分析未完成"}},
    }},
}

OPENAPI_SPEC = {
    "openapi": "3.0.3",
    "info": {
        "title": "Open API",
        "version": "1.0.0",
        "description": (
            "对外能力网关。鉴权：`X-App-Id` + `X-Api-Key`（或 `Authorization: Bearer <key>`）。"
            "成功响应统一 `{ code:0, message, data, requestId }`。"
        ),
    },
    "servers": [{"url": "/openapi/v1", "description": "相对当前主机"}],
    "components": {
        "securitySchemes": {
            "ApiKeyHeader": {
                "type": "apiKey",
                "in": "header",
                "name": "X-Api-Key",
            },
            "AppIdHeader": {
                "type": "apiKey",
                "in": "header",
                "name": "X-App-Id",
            },
        },
        "schemas": {
            "Envelope": {
                "type": "object",
                "properties": {
                    "code": {"type": "integer", "example": 0},
                    "message": {"type": "string"},
                    "requestId": {"type": "string"},
                    "data": {"type": "object"},
                },
            }
        },
    },
    "security": [{"ApiKeyHeader": [], "AppIdHeader": []}],
    "paths": {
        **_VL_PATHS,
        "/health": {
            "get": {
                "summary": "存活探测",
                "security": [],
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/capabilities": {
            "get": {
                "summary": "当前应用已授权能力",
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/model-scenarios": {
            "get": {
                "summary": "List model scenarios",
                "description": "Returns public scenario metadata and runtime readiness.",
                "x-required-scope": "model-scenario:read",
                "x-signature-required": True,
                "parameters": _SIGNATURE_HEADERS + [{
                    "name": "phase",
                    "in": "query",
                    "required": False,
                    "schema": {"type": "integer"},
                }],
                "responses": {
                    "200": {
                        "description": "Scenario catalog",
                        "content": {
                            "application/json": {
                                "example": {
                                    "code": 0,
                                    "message": "ok",
                                    "requestId": "req-123",
                                    "data": [{
                                        "modelKey": "yolo26n-obb",
                                        "workbenchType": "obb_detection",
                                        "configured": True,
                                        "ready": True,
                                        "apiReady": True,
                                        "reason": None,
                                        "apiPath": (
                                            "/openapi/v1/model-scenarios/"
                                            "yolo26n-obb/infer"
                                        ),
                                    }],
                                }
                            }
                        },
                    },
                    "400": {"description": "Invalid phase"},
                    "401": {"description": "Invalid credentials"},
                    "403": {"description": "Missing model-scenario:read scope"},
                    "409": {"description": "Request nonce replayed"},
                    "429": _RATE_LIMIT_RESPONSE,
                    "500": {"description": "Sanitized scenario lookup failure"},
                },
            }
        },
        "/model-scenarios/{modelKey}": {
            "get": {
                "summary": "Get model scenario",
                "description": "Returns public capability metadata, input rules, and readiness.",
                "x-required-scope": "model-scenario:read",
                "x-signature-required": True,
                "parameters": _SIGNATURE_HEADERS + [{
                    "name": "modelKey",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                }],
                "responses": {
                    "200": {"description": "Scenario metadata and readiness"},
                    "401": {"description": "Invalid credentials"},
                    "403": {"description": "Missing model-scenario:read scope"},
                    "404": {"description": "Unknown model scenario"},
                    "409": {"description": "Request nonce replayed"},
                    "429": _RATE_LIMIT_RESPONSE,
                    "500": {"description": "Sanitized scenario lookup failure"},
                },
            }
        },
        "/model-scenarios/{modelKey}/infer": {
            "post": {
                "summary": "Run model scenario inference",
                "description": (
                    "Dispatches by the registered model key. The server never accepts a model "
                    "path or runtime library from the caller."
                ),
                "x-required-scope": "model-scenario:infer",
                "x-signature-required": True,
                "parameters": _SIGNATURE_HEADERS + [{
                    "name": "modelKey",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                }],
                "requestBody": {
                    "required": True,
                    "content": {
                        "multipart/form-data": {
                            "schema": {
                                "type": "object",
                                "oneOf": [
                                    {"required": ["file"]},
                                    {"required": ["query", "gallery"]},
                                ],
                                "properties": {
                                    "file": {
                                        "type": "string",
                                        "format": "binary",
                                        "description": "Segmentation or detection image",
                                    },
                                    "query": {
                                        "type": "string",
                                        "format": "binary",
                                        "description": "Vehicle ReID query image",
                                    },
                                    "gallery": {
                                        "type": "array",
                                        "items": {"type": "string", "format": "binary"},
                                        "description": "One or more vehicle ReID gallery images",
                                    },
                                    "points": {"type": "string", "description": "JSON point array"},
                                    "labels": {"type": "string", "description": "JSON point-label array"},
                                    "box": {"type": "string", "description": "JSON [x1,y1,x2,y2]"},
                                    "mode": {"type": "string", "enum": ["prompt", "auto"]},
                                    "precision": {"type": "string", "enum": ["fp32", "int8"]},
                                    "conf": {
                                        "type": "number", "minimum": 0, "maximum": 1,
                                        "description": "Detection/OBB only; segmentation rejects this field.",
                                    },
                                    "imgsz": {
                                        "type": "integer", "minimum": 32, "maximum": 4096,
                                    },
                                    "threshold": {"type": "number", "minimum": 0, "maximum": 1},
                                },
                            }
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "Normalized inference result",
                        "content": {
                            "application/json": {
                                "example": {
                                    "code": 0,
                                    "message": "ok",
                                    "requestId": "req-123",
                                    "data": {
                                        "modelKey": "yolo26n-obb",
                                        "workbench": "obb_detection",
                                        "elapsedMs": 7,
                                        "result": {"detections": [], "count": 0},
                                    },
                                }
                            }
                        },
                    },
                    "400": {"description": "Unavailable scenario or invalid input"},
                    "401": {"description": "Invalid credentials"},
                    "403": {"description": "Missing model-scenario:infer scope"},
                    "413": {"description": "Per-file, aggregate request, file-count, part-count, or pixel limit exceeded"},
                    "409": {"description": "Request nonce replayed"},
                    "429": _RATE_LIMIT_RESPONSE,
                    "500": {"description": "Sanitized inference failure"},
                },
            }
        },
        "/vision/detect": {
            "post": {
                "summary": "图片目标检测",
                "description": "multipart: file, modelId, conf?, draw?, async?=0|1",
                "requestBody": {
                    "required": True,
                    "content": {
                        "multipart/form-data": {
                            "schema": {
                                "type": "object",
                                "required": ["file", "modelId"],
                                "properties": {
                                    "file": {"type": "string", "format": "binary"},
                                    "modelId": {"type": "integer"},
                                    "conf": {"type": "number", "default": 0.25},
                                    "draw": {"type": "string", "default": "1"},
                                    "async": {
                                        "type": "string",
                                        "description": "1=异步，返回 jobId",
                                        "default": "0",
                                    },
                                },
                            }
                        }
                    },
                },
                "responses": {"200": {"description": "检测结果或 jobId"}},
            }
        },
        "/vision/ocr": {
            "post": {
                "summary": "OCR",
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/face/recognize": {
            "post": {
                "summary": "1:N 人脸识别",
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/water/read": {
            "post": {
                "summary": "水位尺读数",
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/jobs/{jobId}": {
            "get": {
                "summary": "查询异步任务",
                "parameters": [
                    {
                        "name": "jobId",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string"},
                    }
                ],
                "responses": {"200": {"description": "任务状态"}},
            }
        },
        "/metrics": {
            "get": {
                "summary": "Prometheus 指标",
                "security": [],
                "responses": {"200": {"description": "text/plain"}},
            }
        },
    },
}

DOCS_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>Open API</title>
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5.17.14/swagger-ui.css"/>
  <style>body{margin:0} .topbar{display:none}</style>
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="https://unpkg.com/swagger-ui-dist@5.17.14/swagger-ui-bundle.js"></script>
  <script>
    window.ui = SwaggerUIBundle({
      url: '/openapi/v1/openapi.json',
      dom_id: '#swagger-ui',
      presets: [SwaggerUIBundle.presets.apis],
      layout: 'BaseLayout'
    });
  </script>
</body>
</html>
"""
