# 8081 模型训练与构建

功能默认关闭。仅在已隔离的 V4 测试环境启用 EDGE_P4_PREVIEW、EDGE_V4_PREVIEW 和 EDGE_PREVIEW_WRITES。沿用测试服务的只读代码、离线网络命名空间、临时目录、测试 SQLite 和独立授权套接字。队列使用 p4_build_run，单进程持有独占锁。请勿将此单元配置到生产环境。

## 运行环境

训练进程沿用 8081 的 bwrap 入口，额外以只读方式挂载以下专用目录。入口必须清除宿主环境，设置 USER、PYTHONPATH=/cpu、YOLO_OFFLINE=true、YOLO_AUTOINSTALL=false，限制 BLAS 和 OMP 线程并隐藏 CUDA。仅限 Linux x86_64。

- /cpu 使用 Python 3.12 配套的 torch 2.11.0+cpu 和 torchvision 0.26.0+cpu。基础环境使用 Ultralytics 8.4.69 和 ONNX Runtime 1.32。/seed/yolo11n.pt 必须匹配工作进程内置摘要。
- /py310 使用独立 CPython 3.10。/compiler 包含 TPU-MLIR 1.31、同版 CPU Torch、numpy 1.24.3、onnx 1.14.1、onnxruntime 1.16.3、onnxsim 0.4.36、onnxruntime_extensions 0.14.0、transformers 5.6.2 及其依赖。编译子进程优先使用沙箱系统 libc。
- 预览授权服务使用 services/vision-license/revision 指定版本，构建校验只读取输入，不写授权账本。

## 验收

在已激活的示例企业项目中，从资源中心下发含使用和训练权限的合成指示灯数据。推荐模式训练 3 轮，按轮暂停、续训。训练成功后保留最佳权重，校验 ONNX 标签和首张验证图输出，按固定验证集计算 AP50 与每类召回率。选择 BM1684X 时自动编译 FP16，编译失败后可单独重试。相同标签顺序可迭代，同一数据摘要和评测配置可对比。测试集不参与拟合或版本选择。

系统将最佳权重、断点与芯片文件保存在实例目录的 p4/任务号 下，ONNX 进入项目版本库。禁止把训练记录中的路径作为外部输入。合成样本只用于验流程。芯片构建完成仍须在专用 SE7 测试机复测精度、吞吐和温度。现有现场盒子不参与此流程。
