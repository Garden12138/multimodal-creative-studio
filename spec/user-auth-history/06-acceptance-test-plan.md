# 06 — 验收测试计划

## 回归基线
V3 release closeout 记录 52 tests passed、0 failed、0 skipped。此次必须重新运行并保留既有测试。

## 认证
- 注册成功、重复用户名、大小写冲突、用户名格式、密码长度。
- DB 不存明文密码；错误密码和不存在用户名统一 401。
- 登录、`/api/auth/me`、刷新恢复、Session 过期、logout 撤销。
- Cookie HttpOnly/SameSite/Max-Age/Secure 正确。
- CSRF 缺失/错误时拒绝状态变更。
- 注册开关关闭时不能注册。
- 登录/注册限流。

## 用户隔离
创建 A/B 两个用户：
- A 创建 image/video/music 各一条。
- B 创建 video 一条。
- A 只看到 A 的三条；B 只看到 B 的一条。
- A 不能查询、下载或删除 B 的 task_id，反向同理。
- 分页和 media_type 筛选不串数据。

## 删除（最重要）
- 单条删除后只从 Studio 历史消失。
- 清空 A 的 video 不影响 A 的 image/music。
- 清空 A 全部不影响 B。
- 删除后 Studio task/file 返回 404。
- 删除操作没有调用 InferenceClient 或下游 HTTP。
- Fake Inference task 和 fake media file 仍存在。
- 文件 hash 删除前后不变。
- 不调用任何 ComfyUI API。

## 旧历史导入
- 必须显式确认。
- 未登录导入 401。
- task_id 格式错误拒绝。
- 同用户重复导入幂等。
- browser_id 被另一用户认领时 409。
- 导入失败不清理 localStorage、不写迁移成功标记。

## 现有功能
Mock 回归 image/video T2V/I2V/FLF/music 的提交、状态查询、文件读取。

## 命令
```bash
python -m unittest discover -s tests -t .
python -m compileall -q studio app.py tests scripts
node --check studio/history_store.js
bash -n scripts/start.sh
bash -n scripts/stop.sh
bash -n scripts/status.sh
bash -n scripts/lib.sh
git diff --check
```
报告实际退出码。Mock 测试与 104 真机验收分开，不要为自动化测试占 GPU。
