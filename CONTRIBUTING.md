# 参与贡献

感谢愿意改进字幕校时台。提交 Issue 或 Pull Request 前，请先看下面的约定。

## 本地验证

```bash
# 1. 核心单元测试（无依赖，Node 18+）
npm test

# 2. 可选：浏览器端到端测试
pip install playwright
python -m playwright install chromium
npm run test:e2e   # 等价于 python3 tests/e2e.py
```

提交前也可以先看一下 `.github/ISSUE_TEMPLATE/` 和 `.github/PULL_REQUEST_TEMPLATE.md` 里的约定。

## 必须遵守的设计约束

1. **单文件交付**：`index.html` 必须继续作为独立、可直接打开的单文件应用存在。CSS 与 JavaScript 保持内联，不引入构建步骤、包管理器依赖或外部 CDN 资源。
2. **离线与隐私**：不添加任何网络请求、远程字体、远程图片、统计脚本或上传逻辑；不要放宽 `<meta http-equiv="Content-Security-Policy">`。
3. **核心逻辑纯函数化**：解析、平移、重排、帧率换算、体检和自动修复放在 `CORE:START` / `CORE:END` 之间，不访问 DOM；每个行为变化都在 `tests/core.test.mjs` 中补充用例。
4. **不可变输入**：核心操作返回新数组，不修改传入的 `cues`。
5. **文案与界面**：界面使用简体中文；保持冷峻的控制台风格与现有间距、颜色变量，不引入“AI 渐变”或过度圆角卡片。
6. **错误可理解**：面向用户的报错要说清哪里错了、该怎么改，不直接抛出堆栈。

## 提交 Pull Request

- 从 `main` 拉分支，保持一次 PR 只做一件事。
- 说明动机、用户可见的变化和验证方式；界面改动请附上桌面与移动端截图。
- 确认 `npm test` 和 `python3 tests/e2e.py` 均通过（后者如果本地装了 Playwright）。
- 新增功能请在 README 的功能表 / 使用指南中同步说明；已知限制也请如实写入。

## 报告问题

提 Issue 时请尽量附上：

- 浏览器与操作系统版本；
- 能复现问题的最小 SRT 片段（注意隐去敏感内容）；
- 你期望的时间变化与实际结果；
- 控制台是否有报错（F12 → Console）。