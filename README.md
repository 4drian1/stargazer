<div align="center">

# Stargazer · A股智能盯盘助手

**盘后选股 → 交易计划 → 盘中提醒 → 复盘研究，一条链路本地闭环**

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask)](https://flask.palletsprojects.com/)
[![MCP](https://img.shields.io/badge/MCP-11%20Tools-ff8500)](https://modelcontextprotocol.io/)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows)](https://www.microsoft.com/windows)
[![License](https://img.shields.io/badge/License-Study%20Only-green)](LICENSE)

*判断与表达分离：垂直模型下判断，LLM 只做调度与表达，交易全程模拟*

</div>

---

> **作者的话**：目前这个项目只是我自己使用的，内置了我的 A 股交易战法（基于黄金分割的绿盘低吸），
> 训练的模型也是根据这套战法训练的，做这个 Agent 主要是平常不用一直盯盘。bug 可能有点多，
> 自己一个人测试不到那么全面。主要流程是盘后选股制定计划，第二天按计划推送并人工交易。
> 之后会持续维护，有什么问题都可以跟我提 :)

## 📸 界面预览（完整版工作台）

| 总览（指数K线 · 黄金位 · 风险分析） | 交易计划（模型计划 · 关注区） |
| :---: | :---: |
| ![总览](full_edition/docs/screenshots/shot_overview.png) | ![交易计划](full_edition/docs/screenshots/shot_plan.png) |
| **策略规则（可视化编辑 · 人话预览）** | **复盘 · 研究（回测 · 因子）** |
| ![策略规则](full_edition/docs/screenshots/shot_strategy.png) | ![复盘研究](full_edition/docs/screenshots/shot_review.png) |

## 🏗️ 架构

![架构图](full_edition/docs/architecture.png)

**设计原则：判断与表达分离。** 选股（Tarot）、信息（Corvus）、风险（Pyxis）三类判断
分别由自研垂直模型承担；LLM 只负责工具编排与自然语言交互，**不参与定价类决策**，
从架构上规避大模型幻觉影响交易判断。

## ✨ 功能特性

- 📈 **盘后选股** — 规则引擎全市场筛选（~5500 只 / 约 2–3 分钟），内置「绿盘低吸+黄金分割」；
  黄金分割观察区 = 确认波段（端点前后各 2 根 K 线验证）+ 斐波那契回撤位
- 📋 **交易计划** — 生效计划 / 待确认草案分开展示；关注区、入场信号、有效期逐卡呈现；
  监控板块强势股池（多级黄金观察区）
- 🔔 **盘中监控** — 逐根已收盘 5 分钟 K 线判定触发；缺数据标「待核验」、补齐后重判；
  event 级幂等，已送达提醒绝不重复；钉钉机器人 / Pushplus 推送
- 💼 **持仓与观察名单** — 模拟持仓浮动盈亏、观察条目（目标价/止损/策略）
- 🔬 **复盘研究** — 信号回测（佣金/滑点/印花税、T+1、资金曲线）、单因子 Rank IC、
  因子组合挖掘（嵌套留出防前视）
- 🛠️ **规则工作台** — 指标分组下拉、条件实时转自然语言、预览差异、版本化发布；
  已冻结计划永远绑定原版本
- 🤖 **智能助手** — 对话式操作与问答；MCP Server（11 工具，stdio）+ 钉钉 Stream 机器人反向调用
- 💾 **数据闭环** — 本地通达信数据快照化（指纹校验），扫描/导入/联网补缺，失败回滚

## 📁 仓库组成

| 目录 | 说明 |
|---|---|
| `full_edition/` | **完整版**：规则引擎 + Web 工作台（9 页）+ MCP/钉钉 Agent（本页截图均来自此） |
| `stargazer_desktop/` | 生产桌面版：pywebview + Flask 单实例应用（交易计划/助手/持仓/Corvus） |
| `stargazer_ml/` | 垂直模型训练与推理（Tarot 选股 / Pyxis 风险） |
| `corvus/` | 信息采集链（公告/快讯/全球市场快照） |
| `stargazer_plan/` | 交易计划库（CLI / 状态机） |
| `c3/` | 数据与缓存工具 |

## 🚀 快速开始（完整版）

**环境要求**：Windows · Python 3.10+ · 本地通达信数据（vipdoc）

```bat
git clone https://github.com/4drian1/stargazer.git
cd stargazer/full_edition
start.bat
```

首次运行自动创建隔离环境并安装依赖，随后浏览器打开 `http://127.0.0.1:17891`。
数据准备：默认读取本地通达信 vipdoc（页面「数据来源」可改），首次使用
`python -m full.build_snapshot` 构建快照。

打包好的试用程序（免装 Python）见 [Releases](https://github.com/4drian1/stargazer/releases)。

## 🧪 工程保障

- 历史回放与盘中判定**共用同一套因子计算**，杜绝口径分叉
- 每次运行绑定**快照指纹**，可复现、可审计
- 多组回归：盘前截点防前视、进程中断续跑回执零重复、数据缺口兜底、黄金区边界
- jsdom 真实渲染冒烟：9 个页面逐页点击验证

## ⚠️ 免责声明

本项目为个人学习与研究用途，所有交易动作均为**本地模拟**，不连接券商实盘，
不构成任何投资建议。市场有风险，投资需谨慎。
