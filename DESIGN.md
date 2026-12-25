---
name: AI 云边协同平台
description: 以浅蓝点云和白色导航引导操作，在浅色工作区核对模型与训练数据。
colors:
  primary: "#145ed8"
  sea: "#172e48"
  launch: "#eaf3ff"
  cyan: "#53ebdc"
  cyan-ink: "#062737"
  secondary-action: "#ffffff"
  workspace: "#f1f5f9"
  paper: "#ffffff"
  ink: "#172e48"
  line: "#dbe4ee"
  done: "#007e6d"
  failed: "#c33934"
typography:
  headline:
    fontSize: "30px"
    fontWeight: 650
    lineHeight: 1.35
    letterSpacing: "1px"
  title:
    fontSize: "18px"
    fontWeight: 650
    lineHeight: 1.35
  body:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif'
    fontSize: "14px"
  metric:
    fontFamily: "Arial, sans-serif"
    fontSize: "30px"
    fontWeight: 600
    lineHeight: 1.1
  label:
    fontSize: "13px"
rounded:
  action: "7px"
  form: "8px"
  panel: "11px"
  launch: "12px"
spacing:
  action-gap: "12px"
  panel-gap: "18px"
  panel-inset: "22px"
components:
  action-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.paper}"
    rounded: "{rounded.action}"
    height: "39px"
    padding: "0 19px"
  action-secondary:
    backgroundColor: "{colors.secondary-action}"
    textColor: "{colors.ink}"
    rounded: "{rounded.action}"
    height: "39px"
    padding: "0 19px"
  shortcut:
    height: "40px"
    padding: "0 13px"
    rounded: "6px"
  panel:
    backgroundColor: "{colors.paper}"
    rounded: "{rounded.panel}"
  training-state:
    textColor: "{colors.primary}"
    typography: "{typography.label}"
  search:
    width: "208px"
    padding: "7px 12px"
    rounded: "{rounded.action}"
  submit:
    backgroundColor: "#115ed6"
    textColor: "{colors.paper}"
    height: "48px"
    rounded: "{rounded.form}"
    width: "100%"
---
# Design System: AI 云边协同平台

## Overview

**Creative North Star: "工业视觉工作台"**

门户和登录页使用青蓝点云。工作台按当前工作组织展示最近项目，控制台提供浅色与深色主题。曲面退到标题和操作后方，静止时也能看清轮廓。

工作区用白底、细线和对齐的数字组织信息。用户从任务入口进入工具，也可以先核对权重、训练轮次和模型分布。

**Key Characteristics:**
- 白色导航和浅蓝灰工作区通过细线分区。
- 项目内按数据、模型、部署排列，授权和记录独立可查。
- 训练状态同时显示圆点和中文名称。

## Colors

高对比度蓝色用于主要操作、链接和训练中的任务。已完成用深青绿，失败用红色。门户统计的是已启用模型，工作台统计的是模型总数，保留各自的标签。

## Typography

工作台中文正文优先使用系统字体，回退到苹方和微软雅黑。主标题、面板标题和表头形成三级层次。数据区启用等宽数字，概览数字用 Arial。门户正文为 15px，行高 1.6，较长的介绍文字单独换行。

## Layout

- 控制台侧栏默认宽 220px，折叠后为 64px。视口宽度不超过 829px 时改用抽屉，工作区四周留 12px。
- 工作台最大宽度为 1640px。训练记录与模型分布按 1.45 比 1 分栏。容器宽度不超过 785px 时上下排列，概览改为三列。不超过 650px 时保留名称、轮次和状态，隐藏指标列。
- 门户内容宽度取视口的 90%，上限为 1220px。视口宽度不超过 680px 时场景与图表改为单列。登录页左右分区占 54% 和 46%，不超过 799px 时表单位于品牌区下方。

## Elevation & Depth

工作台面板靠浅色描边分区。模型分布的选中按钮使用轻阴影（`0 1px 3px #0e244320`），侧栏当前菜单采用浅蓝色填充和深蓝色文字。

## Shapes

操作按钮和输入框的圆角小于面板。进度条与分布条分别高 5px 和 9px。状态圆点直径为 7px，与文字同色。

## Components

- **任务入口**沿用图标加文字。主要入口使用蓝底白字，次要入口使用白底和浅蓝描边。控制台链接和按钮的键盘焦点用 3px 青蓝色轮廓标识。
- **侧栏快捷入口**按权限显示，实时监控排在三项模型操作之后。悬停时整行提亮。
- **数据面板**把切换和查看全部放在顶部。训练记录可整行进入详情，模型分布用横条比较数量，数值右对齐。加载失败显示重试，空列表显示暂无数据。
- **场景搜索**在门户与工作台按关键词筛选。无结果时保留输入内容并显示提示。
- **登录表单**保留可见标签和空白初值，提交期间禁用登录按钮。登录使用平台名称文字和静态点云。开启减少动态效果后关闭错误抖动。

## Do's and Don'ts

### Do:

- **Do** 让点云随画布尺寸重绘，保留标题和操作的阅读空间。
- **Do** 在概览中用「—」表示未知值，用「0」表示已确认的零值。

### Don't:

- **Don't** 仅靠颜色传达训练状态。
- **Don't** 在登录表单中预填演示账号或密码。
