# 设备授权预览

控制台通过 Flask 校验工作组织、项目归属、成员和角色。Go 独占写入测试账本，服务间使用权限为 0600 的 Unix 套接字和独立凭据。开发仓库公开，授权核心保留在受限仓库。revision 固定所需的私有提交，构建脚本只读取本地授权副本，临时目录按模块编译，保留原 Go 测试。禁止将私有源码、构建产物、设备身份和账本上传到此仓库。

## 构建和配置

在 Linux x86_64 目标上使用静态构建。编译主机需有 Go 1.27 和对应模块依赖。将 EDGE_CHECKOUT 指向已授权的本地源码根目录，将 STAGE 设为新建的空目录，模式 0700。在此目录的同级仓库路径下调用脚本时需传绝对输出路径。

```sh
GOOS=linux GOARCH=amd64 ./build.sh "$EDGE_CHECKOUT" "$STAGE/vision-preview"
cp run-preview "$STAGE/"
```

预览部署使用专属用户单元 tigerpro-p02-vision.service，工作目录按该文件设置。启动前确认目标目录全新或为同一预览实例。run-preview 使用独占锁和隔离命名空间，依赖 flock、bubblewrap 和 Python 3。只挂载测试程序、ledger 和 channel，不挂载现场存储、相机或 GPU。模拟身份、签发密钥和测试授权单独保存在 ledger 下。没有 TCP 监听或设备同步。Flask 只读挂载 channel 到 /vision，在清空环境变量后设置以下配置。

|变量|值|
|---|---|
|EDGE_PREVIEW_SOCKET|/vision/preview.sock|
|EDGE_PREVIEW_TOKEN_FILE|/vision/credential|
|EDGE_PREVIEW_WRITES|1 允许模拟操作，默认关闭|

设备清单使用 GET /api/ai/projects/edge/projects 及 GET /api/ai/projects/{pid}/edge/devices。测试操作走 POST /api/ai/projects/{pid}/edge/license-requests。客户端提供请求号与项目修订，设备操作另带设备修订。项目额度需平台管理员设置。其余写操作要求项目管理权和对应功能权限。独立权限包含 ai:edge:list、manage、pool、issue 和 deliver，均以 ai:edge: 开头。默认不授予普通角色。

## 验证与回退

在临时副本上先执行私有模块的 go test ./... 与 go test -tags tigerpreview ./...。保留原模块测试的 web/dist 构建依赖。服务端测试用例见 backend/test_tenant_scope.py。演练顺序为设置项目额度、登记模拟设备、分组、签发、导出、模拟导入并回执、撤销、再次导出和回执。重复发送同一请求，确认修订只前进一次。超时按原请求号查询，确认未处理才重试。测试包保存在隔离服务中，不提供对外下载。授权、模型交付、应用交付和实际运行分别核对。

回退时先关闭预览入口，备份当前独立数据库、测试账本与模拟身份，记录待确认的请求，停止预览授权单元。恢复前一版测试程序和配套数据库。保留恢复点后的独立增量，重新启用前核对修订和回执。不得把测试实例指向现场账本，也不得用旧程序改写新账本。

## V4 客户账户预览

单独创建预览目录，使用本目录的 revision 和 build.sh 构建 vision-preview，复制 run-preview 和 tigerpro-v4-vision.service。服务仅使用该目录中新建的 ledger 和 channel，不能与上一版、现场设备或其他环境复用。沿用上文三个预览变量，将套接字和凭证指向新 channel，再显式启用 EDGE_V4_PREVIEW=1。此时原项目账本写接口关闭。前后端须配套发布，未启用的环境不开放新页面操作。

- 在全部组织视图中以平台管理员选择客户，生成月度或年度套餐授权码。客户激活前可核对五项额度和统一到期日。工作组织为计量单位，项目负责隔离设备和操作明细。模型训练个数仅统计。
- 从设备激活页模拟生成注册码，选择在线或离线激活。离线订单下载后，通过模拟导入取得回执，提交回执后结算。任务启停只影响本机各应用的运行路数。卸载和解绑在确认后归还对应权益。
- GET /api/ai/projects/accounts 列出有权访问的客户和项目。GET 或 POST /api/ai/projects/accounts/{customer}/{pid} 用于状态查询和操作。账户激活和签发使用 pid 为 0 的路径。项目操作需要项目管理权。新增权限为 ai:edge:activate 和 ai:edge:operate。授权码与签名不得写入日志。
- 预览仅验证授权和任务状态。默认使用模拟 BM1684X，容量为 16 路。当前不能用于真实安装、视频采集、GPU 卡时核算、存储限额拦截或硬件验收。模型依赖来自示例或项目已保存应用的当前版本，不传输权重。
- 回退时保留整个 V4 目录及数据库增量，单独核对在途订单和回执。恢复旧测试程序、对应测试库、旧测试授权服务和套接字，核对健康页及模型数。两版账本不互转。
