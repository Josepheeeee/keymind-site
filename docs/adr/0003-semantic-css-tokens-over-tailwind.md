# 前端样式统一收敛到 `tokens.css` 与语义 CSS，移除 Tailwind

前端 V2 放弃 `@tailwindcss/vite`，将全部视觉变量统一收敛至 `frontend/src/styles/tokens.css` 并搭配少量语义 CSS 与基础工具类。此前虽引入了 Tailwind v4，但全仓 `@theme` 自定义品牌色使用率为 0%，实际视觉几乎全部由 1,600+ 行手写语义 CSS 承载，同时造成样式双轨与大量硬编码色值绕开设计变量。

## Considered Options

- **保留 Tailwind v4 并迁移全部手写 CSS**：当前工作台包含大量定制化精密布局（键盘 SVG、波形浮窗、抽屉与对比矩阵），全量改写工具类会带来高改动成本且可读性下降。

## Consequences

- 移除 `@tailwindcss/vite` 与 `tailwindcss` 构建依赖，缩短构建链路并消除样式双轨。
- 新增样式必须复用 `tokens.css` 中的 `--km-*` 语义变量，不再在业务 CSS 中新增裸色值，且无需为少量布局工具类重新引入 Tailwind。
