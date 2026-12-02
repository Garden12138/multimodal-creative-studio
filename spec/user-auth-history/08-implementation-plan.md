# 08 — 建议实施顺序

## Phase 0：基线
确认 Git 状态、main commit、运行现有 52 项测试，记录当前 API/UI。

## Phase 1：DB 与认证
新增 SQLite schema/migrations、Argon2id、Session Cookie、CSRF、register/login/logout/me。先通过认证测试。

Gate：未登录不能访问受保护 API；登录刷新可恢复。

## Phase 2：用户历史
新增 Studio history repository；生成任务绑定当前 user_id；新增分页 history API；task/file 加 ownership check。

Gate：A/B 用户完全隔离，image/video/music 请求保持原契约。

## Phase 3：删除
单条删除、清空工作区、清空全部；spy/mock 证明无下游调用、无文件删除。

Gate：Studio 历史消失，Inference/ComfyUI 记录与文件保持原样。

## Phase 4：旧历史导入和前端
登录后显式导入当前浏览器 localStorage；增加 browser_id 防重复认领；新历史改为服务端读取；增加用户菜单和删除确认。

Gate：同账号跨浏览器历史一致，不同账号互相不可见。

## Phase 5：回归与文档
全量测试、更新 README/API/deployment/rollback/acceptance 报告。只交付本地代码，等待用户审核和部署。
