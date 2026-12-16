export const sceneCards = [
  {
    title: "CPU 语音识别",
    desc: "6 类 8 模型 · Paraformer / Zipformer / Whisper / Parakeet / Moonshine / Qwen3",
    to: { path: "/ai/asr" },
  },
  {
    title: "跨镜重识别",
    desc: "ByteTrack 短时跟踪 · 行人/车辆 C++ 外观 · 三档门控 · 证据落库",
    to: { path: "/ai/mtmc" },
  },
  {
    title: "音色克隆 TTS",
    desc: "NeuTTS Air · 英文即时克隆 · 参考音频 + 参考文本",
    to: { path: "/ai/tts" },
  },
  {
    title: "Confucius 语音/翻译",
    desc: "R2T2 转写 · T3PO 翻译 · 独立服务 CPU 推理适配",
    to: { path: "/ai/model" },
  },
  {
    title: "腹部 CT 诊断",
    desc: "达摩院 RADAR · NIfTI 上传 · 多 finding 筛查 · DeepSeek 报告",
    to: { path: "/ai/radar" },
  },
  {
    title: "深蹲计数",
    desc: "姿态估计驱动 · 视频/摄像头会话 · 计数叠加与状态回传",
    to: { path: "/ai/scenarios/squat-counting" },
  },
  {
    title: "生产模型场景",
    desc: "查看场景目录、模型状态和专用工作台",
    to: { path: "/ai/scenarios" },
  },
  {
    title: "模型训练",
    desc: "标准/增强数据增强 · mosaic/mixup/HSV 等超参 · 曲线与 mAP",
    to: { path: "/ai/training" },
  },
  {
    title: "开放词汇检测",
    desc: "OmDet-Turbo · 文本类别零样本检测 · 图像页提示类别",
    to: { path: "/ai/image" },
  },
  {
    title: "多模态定位",
    desc: "VLM-FO1 · 自然语言 / REC 定位 · YOLO 候选 + FO1 筛选",
    to: { path: "/ai/image" },
  },
  {
    title: "MOSS 多人转写",
    desc: "说话人分离 · 时间戳 · 音/视频 · 字幕导出 SRT/ASS",
    to: { path: "/ai/asr" },
  },
  {
    title: "跌倒检测",
    desc: "姿态四指标判定 · 图片/视频/摄像头 · 告警规则与告警音",
    to: { path: "/ai/fall" },
  },
  {
    title: "手势识别",
    desc: "MediaPipe 数字手势 · 中国手语 YOLO · 可多选同跑",
    to: { path: "/ai/handpose" },
  },
  {
    title: "吸烟行为检测",
    desc: "YOLO26s 禁烟区监控 · 吸烟告警规则 · 图片/视频/摄像头",
    to: { path: "/ai/image" },
  },
  {
    title: "屏幕 RTSP 推流",
    desc: "Windows 桌面推流进摄像头/监控墙 · 无实体摄像头联调",
    to: { path: "/camera" },
  },
  {
    title: "人员离岗检测",
    desc: "多工位在岗判定 · 人脸识人 · 移动镜头运动补偿",
    to: { path: "/ai/track", query: { scenario: "absence" } },
  },
  {
    title: "车辆追踪",
    desc: "车牌 OCR · 测速拥堵 · 运动轨迹与过车记录",
    to: { path: "/ai/track", query: { scenario: "vehicle" } },
  },
  {
    title: "通用目标追踪",
    desc: "ByteTrack 多目标 · 区域/越线进出统计",
    to: { path: "/ai/track", query: { scenario: "general" } },
  },
  {
    title: "人脸识别",
    desc: "InsightFace / YuNet+SFace · 底库 1:N · 本地视频",
    to: { path: "/ai/face" },
  },
  {
    title: "行人重识别",
    desc: "Youtu 外观检索 · 框旁像谁/未知 · 可混合人脸",
    to: { path: "/ai/reid" },
  },
  {
    title: "告警中心",
    desc: "烟火 / 聚集 / PPE / 越线 / 跌倒 / 吸烟规则 · 事件与叠加",
    to: { path: "/ai/alert" },
  },
  {
    title: "模型管理",
    desc: "独立根目录 · 权重拉取/多格式转换 · 训练部署闭环",
    to: { path: "/ai/model" },
  },
];

const TASK_LABELS = {
  "wholebody-pose-estimation":"全身姿态", "face-recognition":"人脸识别", "person-reid":"行人重识别",
  "vehicle-reid":"车辆重识别", "image-inpainting":"图像修复", "audio-text-to-text":"音乐理解",
  "visual-diagnosis":"缺陷诊断", obb:"旋转框检测",
  "object-detection": "目标检测",
  "instance-segmentation": "实例分割",
  "interactive-segmentation": "交互分割",
  "pose-estimation": "姿态估计",
  "image-classification": "图像分类",
  "ocr": "OCR(端到端)",
  "text-detection": "文本检测",
  "text-recognition": "文本识别(行)",
  "table-structure": "表格结构",
  "text-classification": "文本分类",
  "zero-shot-classification": "零样本分类",
  "fill-mask": "完形填空",
  translation: "翻译",
  summarization: "摘要",
  "text-generation": "文本生成",
  "token-classification": "实体识别",
  "question-answering": "问答",
  "automatic-speech-recognition": "语音识别",
  "text-to-speech": "语音合成",
  "talking-head": "数字人",
  "abdominal-ct-diagnosis": "腹部CT诊断",
};
export const taskLabel = (t) => TASK_LABELS[t] || t || "其他";
