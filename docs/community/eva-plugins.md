# EVA 应用编排

在「项目中心 → 应用 → 新建应用」中打开画布。组件库提供 2 个输入、13 个推理、57 个后处理、6 个输出组件，另外保留 8 个平台原有组件。可按名称或用途搜索。各组件按本平台的数据结构实现，外部服务需要适配。

## 从模板开始

1. 七节点模板串联视频输入、目标检测、区域过滤、目标跟踪、结果输出、图像编码和 HTTP 上报。上报节点分别接收结果与图片。只在本机验证时删除 HTTP 上报节点，保留图像编码作为最后一个节点。
2. 在检测节点选择有使用权限的模型版本，核对任务类型和类别。区域使用相对于图片宽高的归一化坐标。时序过滤、跟踪、计数要用连续视频验证。单图调试可检查节点结果，不会触发外部服务。
3. 保存版本，在项目中选择版本和摄像头，单路试运行后再发布。试运行仍会检查服务配置，跳过实际外发和设备控制。依赖外部推理返回值的分支需要接好服务后才能验证。图像输入仅用于图片流程。
4. Python 条件仅接受受限的数值、比较和逻辑表达式，例如 `score >= 0.6 and w > 40`。可用变量有 `x y w h score count` 和关键点 `x0 y0 p0` 等。不执行导入、函数调用和脚本。

## 服务适配

管理员在后端进程环境变量 `EVA_SERVICES` 中提供 JSON 对象，重载服务后生效。每个别名对应一个组件类型，画布只填写别名。示例地址无效，接入时替换为实际网关。

```json
{"report":{"type":"sink.http","url":"https://gateway.invalid/report"}}
```

不要将令牌或私有地址写进应用版本或提交到代码库。HTTP 可在服务条目中配置 `token`，请求使用 Bearer 认证。缺少别名、类型不符或协议不支持时禁止启动。

| 组件 | 对接约定 |
| --- | --- |
| `sink.http` | POST JSON，包含 `cameraId`、`type`、`targets`，可选 Base64 `image`。返回 2xx |
| `logic.zoom`、`logic.patrol` | 同样通过 HTTP 网关，变焦增加 `bbox`、`width`、`height`，巡航增加 `preset`。设备协议由网关实现 |
| `detect.face`、`detect.action`、`detect.density`、`logic.external` | HTTP 返回 `detections` 数组，每项含像素坐标 `bbox`（左、上、右、下）、`className`、`confidence`。动作输入使用 `frames`，密度可返回 `count` |
| `sink.zmq`、`sink.preview` | ZeroMQ PUSH 连接 TCP 端点，分别发送 JSON 和 JPEG 字节，需要对端 PULL |
| `sink.video` | FFmpeg 输出 RTSP、RTMP 或 RTMPS，需流媒体服务支持所选编码 |

## 已登录的运行接口

- `GET /api/ai/pipeline/runs/<run_key>/nodes/<node_id>/frame` 获取开启预览的节点最近一帧。暂无画面时返回 404。
- `POST /api/ai/pipeline/runs/<run_key>/trigger/<node_id>` 请求启用了 API 触发的结果节点在下一有效帧输出。仅限正式实例，需要编辑权限。
