# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
模型测试、数据标注与训练人员，兼顾监控值班人员。

## Product Purpose
AI Platform 将模型管理、在线推理、标注、训练、视频监控和告警复核整合在一个中文工作环境内。

## Operating Context
用户可从门户进入控制台，按组织权限选择功能，在服务器上使用自己的模型、数据集及摄像头。进入任务前需要核对模型权重和训练状态。

## Capabilities and Constraints
现有 Vue 3、Element Plus、门户与控制台分开构建。保持原有 API、权限和深链。平台首页隐藏项目门户按钮，登录页无演示账户或预填，公共页面无 GitHub 入口。

## Brand Commitments
使用 AI Platform 名称、AI 图标及登录动画。实用、清晰，有科技感。

## Evidence on Hand
控制台通过 modelApi.list、trainingApi.listDatasets、trainingApi.listJobs 获取模型和训练记录。门户使用自己的统计和健康接口。

## Product Principles
优先完成测试、标注和训练。保留监控入口。区分未知状态和零值。尊重用户已有数据和操作习惯。
