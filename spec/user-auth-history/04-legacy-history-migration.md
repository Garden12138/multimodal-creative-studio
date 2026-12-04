# 04 — V3 localStorage 历史迁移

## 现状
旧键：
- `studio.v2.history`
- `studio.v3.history.image`
- `studio.v3.history.video`
- `studio.v3.history.music`
- `studio.v3.history.migrated`

这些记录没有 user_id。不能在登录时无提示地分配给第一个登录者。

## 交互
登录后检测到旧历史时显示提示：
“当前浏览器存在尚未绑定账号的旧历史。确认导入后，这些记录将归属当前登录账号，并在该账号的其他浏览器显示。请确认它们确实属于你。”

按钮：`导入到当前账号` / `暂不导入`。

必须用户主动确认，不得自动导入。

## 导入
- 使用现有 `StudioHistory.migrateStoredHistories()` 读取并规范化旧记录。
- 浏览器生成 UUID `browser_id`。
- POST `/api/history/import`。
- 校验 task_id 为 32 位 hex；media_type 为 image/video/music；mode 与 media_type 匹配；字段长度、size、seed 等按白名单验证。
- 单次最多 100 条。
- `(user_id, media_type, task_id)` 幂等去重。
- `legacy_history_imports.browser_id` 唯一，一个浏览器只能成功归属一个用户。
- 已被其他账号认领时返回 409，不能再次导入。

## 安全与保留
- 服务端导入成功前不写“已迁移”标记。
- 失败时旧 localStorage 原样保留。
- 成功后保留旧键作短期回滚备份，但正常 UI 只从服务端读历史。
- 不从 Inference API 枚举任务；当前没有可依赖的全量任务列表。
- 旧版本已被 30 条上限挤掉的记录无法恢复，明确告知用户。
- 新生成任务一律写入服务端，不再调用 `rememberTask()` 写 localStorage。
