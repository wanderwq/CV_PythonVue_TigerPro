# SE5 1.0.71 检测适配

只对模型标识与原始 ONNX SHA-256 同时匹配的十个模型启用。重新训练的权重继续使用其训练类别。辅助模型只用于内部定位，不向调用方提供权重。换机需单独恢复以下文件，摘要见 `backend/services/se5_detection.py` 和 `kyeeai_profiles.GRAPHS`。

- `backend/uploads/models/bm-boat/bm-boat.onnx` 和 `backend/runtime/se5/bm-boat-bridge.onnx` 用于舷梯定位。缺失或校验失败时停止安全网推理，避免误判。
- `backend/uploads/models/bm-people/bm-people.onnx` 用于救生衣、个人防护局部检测。缺失时只做整图，图片响应会提示降级。

## 依据和适配范围

从安装包中核对输入比例、输出布局、类别表、辅助通道和裁剪调用关系。适配后的 ONNX 统一使用 RGB、NCHW、除以 255、原生固定尺寸。等比缩放后居中补 114，分别还原两个方向的实际缩放比例。按最高类别分数解码，保留原始分数。原厂设备的完整业务参数、时序、现场标定和告警策略未实机核验。

|模型|检测规则|
|---|---|
|船舶|独立检测。未核实的细分通道保留编号。|
|安全网|整图及最多 3 艘船的局部图定位舷梯。两个模型位置交叠达到小框面积 30% 且至少一个得分达到 0.35，或舷梯达到 0.65 且和船体关联。最多复检 6 个区域，外扩 10%。仅通道 0 为安全网，1 为舷梯。命中仅表示候选，未命中也不能推断未挂网。|
|舱门|独立检测，关闭与开启跨类别去重。|
|救生衣、个人防护|最多 12 个人员区域外扩 5%，结合整图结果后去重。无人时保留整图检测。救生衣 6 个通道保留各自 ID。头部、手等部位不等同于佩戴情况。|
|烟火、动火|烟火分火焰和烟雾。动火只输出通道 0，不用烟火代替作业。|
|游泳、捕鱼|仅输出游泳 0、垂钓 1。人员或鱼竿单独出现不计垂钓。|
|无人机人车|按 8 通道解析，两个小汽车通道保留各自 ID。|

裁剪余量、关联门槛、工作量上限和 NMS 都是平台侧参数。主模型 NMS 默认 0.35（救生衣、防护、安全网、烟火）或 0.40（其余），显式传入优先。交互测试的初始置信度为 0.30（游泳、救生衣）、0.35（动火、捕鱼、无人机人车），其余为 0.25。已保存的流程继续使用自身阈值。

图片结果的 `se5` 提供流程、辅助区域、阈值和运行设备。检测项的 `className` 为中文，`rawClassName` 保留旧名称，`classId` 不变。原有客户端若按字符串匹配应兼容此变化。EVA 类别过滤和告警匹配支持原名称。裁剪检测的 `bbox` 和 `cropBox` 均已投影回输入图片。

回归检查在 backend 目录运行 `python -m pytest -q test_se5_detection.py test_eva_plugins.py test_image_detection.py`。现场启用前应另取带标注的独立数据和连续视频复核误报、漏检与定位。

### 工业模型离线微调与留出评测

在 backend 目录运行。仅加载可信的本地权重。准备单类 YOLO 数据，按原视频、设备或采集批次分组后再裁剪。每组只能进入一个划分。images 与 labels 下分别放置 train、val、test 三个目录，图片使用 .jpg，同名 .txt 中负样本留空。根目录 manifest.json 为记录数组，每项包含 image 文件名、group 来源组、split 划分、sha256 图片摘要及 label 标注文件的 SHA-256。验证器检查组隔离、重复图片、文件清单与框边界。近重复和跨机位泛化仍需人工核查。

```bash
python -m industrial.finetune DATASET original.onnx runs/exp-b --name target --phase B --device 0
python -m industrial.evaluate DATASET runs/exp-b/weights/best.onnx --split val --device 0
python -m industrial.finetune DATASET yolo11n.pt runs/exp-c --name target --phase C --device 0
python -m industrial.evaluate DATASET runs/exp-c/run/weights/best.pt --split val --device 0
```

每次使用新输出目录。A、B 只对已登记结构的原厂权重微调检测头，B 使用多位置匹配。C、D、E 分别从 YOLO11n 独立开始全量训练，D 重复采样训练集，E 用于已补充负样本的新数据集。各阶段均不自动发布。

在验证集上按 0.50 × F1 + 0.30 × AP50 + 0.20 × AP50–95 选定候选，再使用同一清单和 `--split test` 对比原版和候选。整图单次定位将多通道合并，置信度 0.25，NMS IoU 0.40，匹配 IoU 至少 0.50。结果只衡量框的位置。工况分类、视频连续误报与告警需单独评审。若据此再调参，应另留新测试组。

### 煤流异物定位 V6

`bm-coal-other` 支持经摘要核验的原始 ONNX 和本次复测的 V6 PT。V6 使用单类 YOLO11n，输入 640，默认置信度 0.25、NMS IoU 0.40。模型列表使用原 ID，原 ONNX 保留在 V1 存档中。训练产物、图片和私有配置均由服务器管理。

标准图片和视频检测保留整图定位框。置信度至少 0.45 的框再做水平镜像复核，逆变换后按 IoU 至少 0.50 一一匹配。通过双视图确认的框仍需符合回放器的连续帧及持续时间要求。此流程仅供定位及回放复核，保留原有正式告警限制。自选多尺度图片测试、现场告警和不同矿区的效果须单独验证。

后续版本先锁定验证集选择，再检查新留出集和历史回归集。比较时使用相同图片、阈值和 IoU 标准。不得依据测试分数反选权重。更换 PT 须复核新权重摘要及真实回放，未验证的 PT 不得自动沿用该配置。

### kyeeai 参数统计

在模型列表打开「kyeeai 参数统计」或访问 `/console/ai/model?parameters=kyeeai`。默认汇总启用的已登记模型，可按状态、格式、关键字筛选并导出。统计按模型记录累加，包含不同版本各自的权重，选择「候选」单独查看未登记的训练产物，选择「全部」合并查看。ONNX 统计图初始化张量元素（含常量），PT 按模块参数张量去重统计，排除缓冲区，显示权重在文件中的存储类型。PT 尺寸为权重记录的训练尺寸。两种格式的数字不能直接换算为模型容量、速度或显存需求。

接口 `GET /api/ai/model/kyeeai-parameters` 需要 `ai:model:query`，可用 `id` 查询单个模型。训练字段另需 `ai:training:query`，仅展示已关联训练任务中的公开配置项。版本页按权重摘要匹配参数，避免将当前参数套用到历史版本。

### 权重参数自动更新

在采用 `~/tigerpro` 布局的 Linux 服务器上，以运行平台的用户一次性安装定时任务。服务使用平台虚拟环境和同一数据库、上传目录。其他布局需调整工作目录和解释器路径。需要用户服务在注销后继续运行时，确认该账号已启用 linger。

```sh
mkdir -p ~/.config/systemd/user
cp deploy/backend/tigerpro-inventory.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now tigerpro-inventory.timer
systemctl --user list-timers tigerpro-inventory.timer
```

每轮完成约 20 秒后再次检查，统计页和模型详情在前台每 10 秒刷新一次。新增、训练登记、换路径、同名覆盖和来源变化都会自动同步。未变动的权重复用统计，移除或缺失的权重不再计入。版本历史仍按 SHA-256 匹配。索引在上传目录同级的 `runtime/kyeeai-parameters.json`，使用文件锁和原子替换，禁止提交。

支持 ONNX 和保存了模块结构的 Ultralytics PT（torch.save ZIP）。仅静态读取 PT 元数据，不执行 pickle，不占用推理 GPU。仅有 state_dict 或非标准封装的 PT 可能无法统计。解析失败只影响该条，5 分钟后自动重试，替换文件会在下一轮重查。可用 `journalctl --user -u tigerpro-inventory.service` 诊断，必要时从 backend 目录使用服务虚拟环境运行 `python -m services.kyeeai_inventory --force` 全量复查。

### 候选版本的查看与微调

在「模型管理 → kyeeai 参数统计 → 候选」按 T 任务号、名称或版本检索，点击「查看测试」进入对应系列和版次。需要模型和训练查询权限。仅统计来源为 kyeeai 的独立系列中已完成且未登记的训练产物，登记后改按模型 ID 统计。缺失、路径异常或摘要不符的权重不会计入参数合计。

- 「候选测试」支持图片、视频抽帧（每次最多 8 帧）和已授权摄像头抓拍。每帧仅调用训练任务的检测接口，不触发告警，不修改线上应用。
- 「版本对比」展示网络参数和训练配置。独立测试分组一致时额外显示测评差值。不同分组不可直接比较。
- 「基于 Vx 微调」沿用父版本权重，可调整训练数据和参数。PT 使用 Ultralytics，兼容的 ONNX 微调检测头。仅管理员或有权限的资源所有者可创建训练任务，创建后手动启动。创建和运行时均核对父版本文件和 SHA-256。
- 候选不自动登记、不推荐、不切换应用绑定。参数索引由同一定时器维护，无需迁移原版本数据。

### 工坊工业辅助定位

工坊图片测试在原模型未出框时，可用「辅助定位」复核刮泥区、油位指示器和输电间隔棒。表单参数为 `industrialReview=1`。关闭后重新检测可对比原模型。发布样例、实时取帧、应用编排和生产权重不切换。管理端无告警规则的文件视频也支持这三类模型。间隔棒的文件视频单独走下述连续帧复核流程。

- 先校验 SE5 原模型。间隔棒先用原模型缩放近景并排除绝缘子。仍未出框时，使用对应系列 D 轮单类微调权重。辅助框使用独立的类别名称和通道，带有 `reviewOnly`，不触发正式告警。微调模型的框不进入时序事件。
- 三个辅助文件位于 `backend/runtime/se5/<model_key>-review.onnx`，必须和 `services/industrial_review.py` 中的 SHA-256 一致。迁移时单独备份，缺失时仅返回原模型结果。原始 D 轮权重按 640×640、静态 ONNX、opset 17、不简化导出。重新导出应重新核验文件和效果。
- 刮泥样图使用 0.10 阈值，要求多个视野一致，不判断运行状态。油位样图使用 0.25，另有表盘和长条视窗的置信度与形状过滤，不读取油位数值。间隔棒样图使用 0.25，辅助版要求整图与镜像一致，不判断缺陷。通用视频入口沿用用户指定的阈值。
- 回归检查可在 backend 运行 `python -m pytest -q test_industrial_review.py test_se5_detection.py test_se5_replay.py`。现场验收须另取未用于调参的站点、设备和连续视频，不能用工坊样图出框数代替准确率。

### 输电间隔棒文件视频

在「视频检测」选择输电间隔棒（`bm-electric-spacer`），上传视频，保持「启用告警」关闭，建议先用默认置信度 0.25。仅适用于已校验的 SE5 原版和管理端文件视频任务。图片继续使用 D 版辅助权重，告警任务、摄像头和线上应用沿用原流程。

- 额外安装 `backend/runtime/se5/bm-electric-spacer-video.onnx`。G 版为 960 像素方形输入的单类 ONNX，SHA-256 见 `services/industrial_review.py`。缺失时保留原模型输出并在 `industrialReview.enabled` 返回 false，校验不通过则停止任务。
- 原图与水平翻转图分别检测并映射回原坐标。辅助框最低置信度取用户设置与 0.35 中的较大值。低于 0.50 须两个视图框的 IoU 至少为 0.50。排除重叠绝缘子，连续关联满 3 帧才显示「间隔棒候选」。原模型独立命中须连续 4 帧，获得已确认辅助框支持时优先显示原框。同一位置去重，跟踪中断不补画。
- 任务结果 `industrialReview.confirmedFrames` 统计显示辅助框的帧数。辅助框不参与回放事件或正式告警，不能据此推断金具松动、缺失或损伤。
- G 版基于 D 版继续微调。使用 [PLAD](https://github.com/andreluizbvs/PLAD) 的 espaçador 类，按拍摄批次分开训练和测试，另加实物图、干扰图及模拟双导线结构。PLAD 包含塔侧金具。两段实拍视频用于流程调试和回归，不计入训练集，也不作为独立现场验收。评估应分别记录标注帧 IoU、整段出框帧数和无目标片段误框。
