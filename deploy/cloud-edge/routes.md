# 旧入口与新导航对照

基于 73a9f0f。使用完整模拟菜单核对路由、跳转和查询参数。实际入口仍按后台权限过滤。场景子页通过扩展中心访问。此表不代表已运行每种算法。

|原功能|链接|新入口|
|---|---|---|
|首页|/index|工作台|
|项目中心|/ai/projects|项目中心|
|模型训练|/ai/training?tab=dataset|数据中心 / 数据集管理|
|模型训练|/ai/training?tab=annotate|数据中心 / 数据标注|
|模型列表|/ai/model|模型中心 / 模型列表|
|模型转换|/ai/model/convert|模型中心 / 模型转换|
|图片检测|/ai/image|模型中心 / 模型测试|
|模型训练|/ai/training?tab=guide|模型中心 / 训练向导|
|模型训练|/ai/training?tab=job|模型中心 / 训练任务|
|应用管理|/ai/applications|应用中心 / 应用管理|
|应用编排|/ai/pipeline|应用中心 / 应用编排|
|流水线指标|/ai/pipeline/metrics|应用中心 / 流水线指标|
|摄像头管理|/camera|设备中心 / 摄像头管理|
|实时监控大屏|/camera/wall|设备中心 / 实时监控|
|告警中心|/ai/alert|设备中心 / 告警中心|
|项目中心|/ai/projects?tab=4|授权中心|
|项目中心|/ai/projects?tab=3|部署中心|
|算法工坊|/ai/workshop|扩展中心 / 算法工坊|
|大模型识别|/ai/vl|扩展中心 / 智能分析|
|算法管理|/ai/vl/algorithms|扩展中心 / 算法管理|
|提示词管理|/ai/vl/prompts|扩展中心 / 提示词管理|
|分析记录|/ai/vl/history|扩展中心 / 分析记录|
|大模型配置|/ai/vl/settings|扩展中心 / 大模型配置|
|视频检测|/ai/video|扩展中心 / 视频检测|
|摄像头实时检测|/ai/camera|扩展中心 / 摄像头实时检测|
|图像分类|/ai/imgcls|扩展中心 / 图像分类|
|实时分类|/ai/livecls|扩展中心 / 实时分类|
|图像分割|/ai/segment|扩展中心 / 图像分割|
|图像修复|/ai/inpaint|扩展中心 / 图像修复|
|目标追踪|/ai/track|扩展中心 / 目标追踪|
|人脸识别|/ai/face|扩展中心 / 人脸识别|
|行人重识别|/ai/reid|扩展中心 / 行人重识别|
|跨镜重识别|/ai/mtmc|扩展中心 / 跨镜重识别|
|姿态估计|/ai/pose|扩展中心 / 姿态估计|
|手势识别|/ai/handpose|扩展中心 / 手势识别|
|跌倒检测|/ai/fall|扩展中心 / 跌倒检测|
|人员离岗检测|/ai/absence|扩展中心 / 人员离岗检测|
|车辆追踪|/ai/vehicle|扩展中心 / 车辆追踪|
|文字识别|/ai/ocr|扩展中心 / 文字识别|
|PaddleOCR 识别|/ai/paddleocr|扩展中心 / PaddleOCR 识别|
|表格识别|/ai/table|扩展中心 / 表格识别|
|文本分析|/ai/text|扩展中心 / 文本分析|
|文本生成|/ai/generate|扩展中心 / 文本生成|
|实体识别|/ai/ner|扩展中心 / 实体识别|
|智能问答|/ai/qa|扩展中心 / 智能问答|
|语音识别|/ai/asr|扩展中心 / 语音识别|
|文本转语音|/ai/tts|扩展中心 / 文本转语音|
|数字人合成|/ai/talker|扩展中心 / 数字人合成|
|MOSS-Live 实时交互|/ai/moss-live|扩展中心 / MOSS-Live 实时交互|
|生产模型场景|/ai/scenarios|扩展中心 / 生产模型场景|
|缺陷诊断|/ai/defect|扩展中心 / 缺陷诊断|
|海上平台烟火安防|/ai/offshore-fire|扩展中心 / 海上平台烟火安防|
|水位检测|/ai/water|扩展中心 / 水位检测|
|羽毛球分析|/ai/badminton|扩展中心 / 羽毛球分析|
|腹部CT诊断|/ai/radar|扩展中心 / 腹部CT诊断|
|用户管理|/system/user|系统管理 / 用户管理|
|角色管理|/system/role|系统管理 / 角色管理|
|部门管理|/system/dept|系统管理 / 部门管理|
|岗位管理|/system/job|系统管理 / 岗位管理|
|菜单管理|/system/menu|系统管理 / 菜单管理|
|开放平台|/system/open-app|系统管理 / 开放平台|

训练页无参数时打开数据集。车辆追踪和人员离岗保留原跳转。登录、注册和根目录跳转保留。

|场景|入口|
|---|---|
|交互分割场景|/ai/scenarios/interactive-segmentation|
|车辆 ReID 场景|/ai/scenarios/vehicle-reid|
|车牌检测场景|/ai/scenarios/plate-detection|
|旋转框 OBB 场景|/ai/scenarios/obb-detection|
|车牌四点场景|/ai/scenarios/plate-pose|
|人脸识别场景|/ai/scenarios/face-recognition|
|脑部影像病灶检测场景|/ai/scenarios/medical-detection|
|腹部 CT 诊断场景|/ai/scenarios/abdominal-ct|
|图像修复场景|/ai/scenarios/image-inpainting|
|图像分类场景|/ai/scenarios/image-classification|
|多模态定位场景|/ai/scenarios/multimodal-grounding|
|人体姿态估计场景|/ai/scenarios/body-pose|
|健身蹲起计数场景|/ai/scenarios/squat-counting|
|PPE 防护检测场景|/ai/scenarios/ppe-detection|
|吸烟行为检测场景|/ai/scenarios/smoking-detection|
|跌倒行为检测场景|/ai/scenarios/fall-detection|
|打架检测场景|/ai/scenarios/fight-detection|
|武器检测场景|/ai/scenarios/weapon-detection|
|烟火检测场景|/ai/scenarios/fire-smoke|
|手机使用检测场景|/ai/scenarios/mobile-phone|
|实例分割场景|/ai/scenarios/instance-segmentation|
|开放词汇检测场景|/ai/scenarios/open-vocab-detection|
|通用目标检测场景|/ai/scenarios/general-detection|
|手语识别场景|/ai/scenarios/sign-language|
|手部姿态场景|/ai/scenarios/hand-pose|
|工业缺陷诊断场景|/ai/scenarios/industrial-diagnosis|
|行人 ReID 场景|/ai/scenarios/person-reid|
|鱼类检测场景|/ai/scenarios/fish-detection|
|羽毛球检测场景|/ai/scenarios/badminton-ball|
|火箭回收检测场景|/ai/scenarios/rocket-detect|
|文档 OCR 场景|/ai/scenarios/document-ocr|
|命名实体识别场景|/ai/scenarios/ner|
|文本分类场景|/ai/scenarios/text-classification|
|零样本文本分类场景|/ai/scenarios/zero-shot-text|
|完形填空场景|/ai/scenarios/fill-mask|
|文本摘要场景|/ai/scenarios/summarization|
|机器翻译场景|/ai/scenarios/translation|
|抽取式问答场景|/ai/scenarios/question-answering|
|语音合成场景|/ai/scenarios/text-to-speech|
|语音识别场景|/ai/scenarios/speech-recognition|
|数字人场景|/ai/scenarios/talking-head|

|旧场景链接|兼容跳转|
|---|---|
|/ai/scenarios/efficient-sam|/ai/scenarios/interactive-segmentation?model=efficient-sam|
|/ai/scenarios/mobile-sam|/ai/scenarios/interactive-segmentation?model=mobile-sam|
|/ai/scenarios/clip-reid-vehicle|/ai/scenarios/vehicle-reid?model=clip-reid-vehicle|
|/ai/scenarios/transreid-vehicle|/ai/scenarios/vehicle-reid?model=transreid-vehicle|
|/ai/scenarios/vehicle-vit-reid|/ai/scenarios/vehicle-reid?model=vehicle-vit-reid|
|/ai/scenarios/keremberke-yolov5m-license-plate|/ai/scenarios/plate-detection?model=keremberke-yolov5m-license-plate|
|/ai/scenarios/keremberke-yolov5n-license-plate|/ai/scenarios/plate-detection?model=keremberke-yolov5n-license-plate|
|/ai/scenarios/yolo26n-p2-plate|/ai/scenarios/plate-detection?model=yolo26n-p2-plate|
|/ai/scenarios/yolo26n-plate|/ai/scenarios/plate-detection?model=yolo26n-plate|
|/ai/scenarios/yolov11-license-plate-n|/ai/scenarios/plate-detection?model=yolov11-license-plate-n|
|/ai/scenarios/yolov11-license-plate-s|/ai/scenarios/plate-detection?model=yolov11-license-plate-s|
|/ai/scenarios/yolov8-license-plate|/ai/scenarios/plate-detection?model=yolov8-license-plate|
|/ai/scenarios/sec-plate-yolov8|/ai/scenarios/plate-detection?model=sec-plate-yolov8|
|/ai/scenarios/yolo26n-obb|/ai/scenarios/obb-detection?model=yolo26n-obb|
|/ai/scenarios/yolo-master-obb-n|/ai/scenarios/obb-detection?model=yolo-master-obb-n|
|/ai/scenarios/yolo26s-plate-pose|/ai/scenarios/plate-pose?model=yolo26s-plate-pose|
|/ai/scenarios/insightface-buffalo-l|/ai/scenarios/face-recognition?model=insightface-buffalo-l|
|/ai/scenarios/insightface-buffalo-s|/ai/scenarios/face-recognition?model=insightface-buffalo-s|
|/ai/scenarios/opencv-yunet-sface|/ai/scenarios/face-recognition?model=opencv-yunet-sface|
|/ai/scenarios/brain-tumor-yolo-opennoor|/ai/scenarios/medical-detection?model=brain-tumor-yolo-opennoor|
|/ai/scenarios/radar-abdominal-ct|/ai/scenarios/abdominal-ct?model=radar-abdominal-ct|
|/ai/scenarios/inpainting-lama|/ai/scenarios/image-inpainting?model=inpainting-lama|
|/ai/scenarios/mobilenet-v2|/ai/scenarios/image-classification?model=mobilenet-v2|
|/ai/scenarios/vit-base|/ai/scenarios/image-classification?model=vit-base|
|/ai/scenarios/yolo-master-cls-n|/ai/scenarios/image-classification?model=yolo-master-cls-n|
|/ai/scenarios/vlm-fo1-3b|/ai/scenarios/multimodal-grounding?model=vlm-fo1-3b|
|/ai/scenarios/dwpose-m|/ai/scenarios/body-pose?model=dwpose-m|
|/ai/scenarios/rtmo-m|/ai/scenarios/body-pose?model=rtmo-m|
|/ai/scenarios/rtmo-s|/ai/scenarios/body-pose?model=rtmo-s|
|/ai/scenarios/rtmpose-m|/ai/scenarios/body-pose?model=rtmpose-m|
|/ai/scenarios/yolo-master-pose-n|/ai/scenarios/body-pose?model=yolo-master-pose-n|
|/ai/scenarios/yolo11n-pose|/ai/scenarios/body-pose?model=yolo11n-pose|
|/ai/scenarios/yolo26n-pose|/ai/scenarios/body-pose?model=yolo26n-pose|
|/ai/scenarios/ppe-detection|/ai/scenarios/ppe-detection?model=ppe-detection|
|/ai/scenarios/sec-helmet-yolov8s|/ai/scenarios/ppe-detection?model=sec-helmet-yolov8s|
|/ai/scenarios/sec-ppe-yolo|/ai/scenarios/ppe-detection?model=sec-ppe-yolo|
|/ai/scenarios/damoyolo-cigarette|/ai/scenarios/smoking-detection?model=damoyolo-cigarette|
|/ai/scenarios/yolo26-smoking-detection|/ai/scenarios/smoking-detection?model=yolo26-smoking-detection|
|/ai/scenarios/yolo8-smoking-behavior|/ai/scenarios/smoking-detection?model=yolo8-smoking-behavior|
|/ai/scenarios/sec-fall-yolo11n|/ai/scenarios/fall-detection?model=sec-fall-yolo11n|
|/ai/scenarios/sec-fight-nano|/ai/scenarios/fight-detection?model=sec-fight-nano|
|/ai/scenarios/sec-fight-small|/ai/scenarios/fight-detection?model=sec-fight-small|
|/ai/scenarios/sec-weapon-yolov8|/ai/scenarios/weapon-detection?model=sec-weapon-yolov8|
|/ai/scenarios/sec-fire-collision-yolo11|/ai/scenarios/fire-smoke?model=sec-fire-collision-yolo11|
|/ai/scenarios/sec-fire-forest-yolov8|/ai/scenarios/fire-smoke?model=sec-fire-forest-yolov8|
|/ai/scenarios/sec-fire-yolov8n|/ai/scenarios/fire-smoke?model=sec-fire-yolov8n|
|/ai/scenarios/fire-smoke-detection|/ai/scenarios/fire-smoke?model=fire-smoke-detection|
|/ai/scenarios/yolov8n-mobile-phone|/ai/scenarios/mobile-phone?model=yolov8n-mobile-phone|
|/ai/scenarios/rf-detr-seg-medium|/ai/scenarios/instance-segmentation?model=rf-detr-seg-medium|
|/ai/scenarios/yolo-master-seg-n|/ai/scenarios/instance-segmentation?model=yolo-master-seg-n|
|/ai/scenarios/yoloe-26s-seg|/ai/scenarios/instance-segmentation?model=yoloe-26s-seg|
|/ai/scenarios/omdet-turbo-swin-tiny|/ai/scenarios/open-vocab-detection?model=omdet-turbo-swin-tiny|
|/ai/scenarios/sec-fall-coco-yolov12m|/ai/scenarios/general-detection?model=sec-fall-coco-yolov12m|
|/ai/scenarios/detr-resnet-50|/ai/scenarios/general-detection?model=detr-resnet-50|
|/ai/scenarios/rf-detr-medium|/ai/scenarios/general-detection?model=rf-detr-medium|
|/ai/scenarios/yolo-master-esmoe-n|/ai/scenarios/general-detection?model=yolo-master-esmoe-n|
|/ai/scenarios/yolo-master-esmoe-s|/ai/scenarios/general-detection?model=yolo-master-esmoe-s|
|/ai/scenarios/yolo-master-v01-n|/ai/scenarios/general-detection?model=yolo-master-v01-n|
|/ai/scenarios/yolo26n|/ai/scenarios/general-detection?model=yolo26n|
|/ai/scenarios/yolo26s|/ai/scenarios/general-detection?model=yolo26s|
|/ai/scenarios/chinese-sign-language-tigerhhzz-yolo11s|/ai/scenarios/sign-language?model=chinese-sign-language-tigerhhzz-yolo11s|
|/ai/scenarios/opencv-handpose-mediapipe|/ai/scenarios/hand-pose?model=opencv-handpose-mediapipe|
|/ai/scenarios/qwen3-vl-seg-cloud|/ai/scenarios/industrial-diagnosis?model=qwen3-vl-seg-cloud|
|/ai/scenarios/clip-reid-person|/ai/scenarios/person-reid?model=clip-reid-person|
|/ai/scenarios/opencv-person-reid-youtu|/ai/scenarios/person-reid?model=opencv-person-reid-youtu|
|/ai/scenarios/osnet-x1-0|/ai/scenarios/person-reid?model=osnet-x1-0|
|/ai/scenarios/yolo11-fish-detector-grayscale|/ai/scenarios/fish-detection?model=yolo11-fish-detector-grayscale|
|/ai/scenarios/yolo11s-ball|/ai/scenarios/badminton-ball?model=yolo11s-ball|
|/ai/scenarios/rocket-detect-nasaspaceflight|/ai/scenarios/rocket-detect?model=rocket-detect-nasaspaceflight|
|/ai/scenarios/PP-OCRv6_tiny_det_onnx|/ai/scenarios/document-ocr?model=PP-OCRv6_tiny_det_onnx|
|/ai/scenarios/PP-OCRv6_tiny_rec_onnx|/ai/scenarios/document-ocr?model=PP-OCRv6_tiny_rec_onnx|
|/ai/scenarios/PP-OCRv6_small_det_onnx|/ai/scenarios/document-ocr?model=PP-OCRv6_small_det_onnx|
|/ai/scenarios/PP-OCRv6_small_rec_onnx|/ai/scenarios/document-ocr?model=PP-OCRv6_small_rec_onnx|
|/ai/scenarios/PP-OCRv6_medium_det_onnx|/ai/scenarios/document-ocr?model=PP-OCRv6_medium_det_onnx|
|/ai/scenarios/PP-OCRv6_medium_rec_onnx|/ai/scenarios/document-ocr?model=PP-OCRv6_medium_rec_onnx|
|/ai/scenarios/rapidtable-slanet-plus|/ai/scenarios/document-ocr?model=rapidtable-slanet-plus|
|/ai/scenarios/yolov8m-table-extraction|/ai/scenarios/document-ocr?model=yolov8m-table-extraction|
|/ai/scenarios/bert-ner|/ai/scenarios/ner?model=bert-ner|
|/ai/scenarios/bert-emotion|/ai/scenarios/text-classification?model=bert-emotion|
|/ai/scenarios/finbert|/ai/scenarios/text-classification?model=finbert|
|/ai/scenarios/bart-mnli|/ai/scenarios/zero-shot-text?model=bart-mnli|
|/ai/scenarios/bert-fill-mask|/ai/scenarios/fill-mask?model=bert-fill-mask|
|/ai/scenarios/distilbart-cnn|/ai/scenarios/summarization?model=distilbart-cnn|
|/ai/scenarios/opus-mt-en-zh|/ai/scenarios/translation?model=opus-mt-en-zh|
|/ai/scenarios/confucius4-t3po|/ai/scenarios/translation?model=confucius4-t3po|
|/ai/scenarios/confucius4-r2t2|/ai/scenarios/speech-recognition?model=confucius4-r2t2|
|/ai/scenarios/distilbert-squad|/ai/scenarios/question-answering?model=distilbert-squad|
|/ai/scenarios/melotts-zh-en|/ai/scenarios/text-to-speech?model=melotts-zh-en|
|/ai/scenarios/piper-x_low|/ai/scenarios/text-to-speech?model=piper-x_low|
|/ai/scenarios/piper-low|/ai/scenarios/text-to-speech?model=piper-low|
|/ai/scenarios/piper-medium|/ai/scenarios/text-to-speech?model=piper-medium|
|/ai/scenarios/piper-high|/ai/scenarios/text-to-speech?model=piper-high|
|/ai/scenarios/mms-tts-eng|/ai/scenarios/text-to-speech?model=mms-tts-eng|
|/ai/scenarios/vibevoice-realtime|/ai/scenarios/text-to-speech?model=vibevoice-realtime|
|/ai/scenarios/fun-asr-nano|/ai/scenarios/speech-recognition?model=fun-asr-nano|
|/ai/scenarios/moonshine-tiny|/ai/scenarios/speech-recognition?model=moonshine-tiny|
|/ai/scenarios/moss-transcribe-diarize-0p9b|/ai/scenarios/speech-recognition?model=moss-transcribe-diarize-0p9b|
|/ai/scenarios/paraformer-zh|/ai/scenarios/speech-recognition?model=paraformer-zh|
|/ai/scenarios/sensevoice-small|/ai/scenarios/speech-recognition?model=sensevoice-small|
|/ai/scenarios/sensevoice-small-onnx|/ai/scenarios/speech-recognition?model=sensevoice-small-onnx|
|/ai/scenarios/linly-talker|/ai/scenarios/talking-head?model=linly-talker|
