# Open API 接入

业务系统可以通过 `/openapi/v1` 调用平台已有的推理能力。先确认开放应用的权限，再按业务需要调用单图推理或查询异步任务。

## 鉴权与授权

在控制台进入「系统管理 → 开放平台 → 自定义新建」，为开放应用选定能力 Scope。保存时记录 App ID 和一次性显示的 API Key。也可在应用详情中签发密钥。API Key 由调用方服务端保管，生产接入使用 HTTPS 传输。

请求头同时带上 `X-App-Id` 和 `X-Api-Key`。也可以保留 `X-App-Id`，用 `Authorization: Bearer <API Key>` 提交密钥。调用 Open API 使用开放应用密钥。控制台登录 JWT 用于平台内部管理接口。

模型场景接口还会校验 `X-Timestamp`、`X-Nonce` 和 `X-Signature`。时间戳使用 Unix 秒，默认允许与服务器相差 300 秒。每次请求生成新的 nonce，用 API Key 对规范化请求计算 HMAC-SHA256。签名字段及 multipart 规范见 Swagger 的模型场景接口。船舶单图检测使用上面的 App ID 和 API Key。

## 常用接口

下表路径均相对于 `/openapi/v1`。

| 方法与路径 | 用途与权限 |
| --- | --- |
| `GET /health`、`GET /metrics` | 探测服务状态、获取 Prometheus 指标。这两个平台运维接口无需 API Key。 |
| `GET /capabilities`、`GET /catalog` | 查看当前开放应用的 Scope、接口目录及授权状态。 |
| `POST /vision/detect` | 单图目标检测，例如船舶。需要 `vision:detect`。 |
| `POST /vision/ocr`、`POST /face/recognize`、`POST /water/read` | 读图中文字、匹配人脸、读取水位。分别需要 `vision:ocr`、`face:recognize` 和 `water:read`。 |
| `GET /model-scenarios[/{modelKey}]`、`POST /model-scenarios/{modelKey}/infer` | 查询场景模型的元数据和就绪状态、调用已开放的场景推理。分别需要 `model-scenario:read` 或 `model-scenario:infer`，并要求签名。 |
| `GET /jobs/{jobId}` | 查询本应用的异步任务和结果。需要 `jobs:read`。 |
| `/x/{subpath}` | 桥接目录中标记为可桥接的控制台接口。方法、路径和 Scope 以目录为准。 |

在部署地址下打开 `/openapi/v1/docs` 查看 Swagger，或用 `/openapi/v1/openapi.json` 获取接口规范。

# 船舶识别调用示例

## 1. 准备权限和图片

给调用应用授予 `vision:detect`，如需异步查询再加 `jobs:read`。在模型管理确认 V1 权重已就绪，取该记录的数字 ID 作为 `SHIP_MODEL_ID`。该调用直接运行单图检测模型，区域过滤和跟踪属于应用编排链路。

## 2. 同步识别

在调用方设置 `OPEN_API_BASE`（部署地址加 `/openapi/v1`）、`OPEN_API_APP_ID`、`OPEN_API_KEY` 和 `SHIP_MODEL_ID`，将待检测的图片保存为 `ship.jpg`。

```sh
curl -sS --fail-with-body "$OPEN_API_BASE/vision/detect" \
  -H "X-App-Id: $OPEN_API_APP_ID" \
  -H "X-Api-Key: $OPEN_API_KEY" \
  -F "file=@ship.jpg" -F "modelId=$SHIP_MODEL_ID" \
  -F "conf=0.40" -F "draw=0" -F "async=0"
```

HTTP 200 且 `code=0` 表示调用成功。`data.count` 是检出数，`data.detections` 包含 `classId`、`className`、`confidence` 和 `bbox`。`bbox` 为原图像素坐标 `[x1,y1,x2,y2]`。需要带框 JPEG 时将 `draw` 改为 `1`，从 `data.imageBase64` 解码。

## 3. 异步提交和查询

将上面的 `async=0` 改成 `async=1`，提交后把 `data.jobId` 设为 `JOB_ID`。用同一开放应用的凭据查询。异步模式需要部署并启动 Open Job Worker。

```sh
curl -sS --fail-with-body "$OPEN_API_BASE/jobs/$JOB_ID" \
  -H "X-App-Id: $OPEN_API_APP_ID" \
  -H "X-Api-Key: $OPEN_API_KEY"
```

`queued` 或 `running` 时继续轮询。`succeeded` 时读取 `data.result`，`failed` 时读取 `data.error`。如果遇到 HTTP 401 先查应用和密钥，403 查 Scope，429 按限流提示稍后再试。排查时保留 `requestId`。
