# Studio V3.1 历史删除与上游保留验收

日期：2026-12-04  
范围：在 `http://192.168.10.104:8088` 上验证用户隔离，以及删除一条 Studio 历史后上游任务和原始文件是否仍在。没有改代码、数据库、配置或推理服务，没有提交或推送。

## A. 环境信息

| 项 | 结果 |
|---|---|
| 分支 | `feature/user-auth-history` |
| Git SHA | `3134c8ac9ebc68e4d92611a213e126ab117f511e` |
| 未提交内容 | 已有未跟踪的 Music3 验收报告和资料目录。本次没有改它们 |
| Studio | `GET /api/health` 200。web、inference 为 `ok`，image、video、music 为 `ok` |
| Inference API | 从本机访问 `8090/v1/health` 返回 403，错误码 `NETWORK_DENIED`。服务有响应。没有读取或打印 API Key |
| 图片 ComfyUI 8190 | `/system_stats` 200 |
| 视频 ComfyUI 8189 | `/system_stats` 200 |
| Music3 8191 | 只做了一次只读 `/system_stats`，返回 200。没有提交、删除或重启 |
| 进程 PID | 未核对。本机 SSH 到 104 被拒绝 |
| 测试账号 | QA-A 生成并删除测试图片。QA-B 做隔离和越权删除。报告不写真实用户名 |

代码确认：

- 历史在 Studio 用户库的 `studio_task_history`，按 `user_id + media_type + task_id` 关联。
- 列表接口是 `GET /api/history?media_type=`，只查当前登录用户。
- 单条删除是 `DELETE /api/history/{media_type}/{task_id}`。SQL 条件包含当前 `user_id`。不存在返回 404。
- 删除函数只执行这一条 SQL，不调用 Inference API 或 ComfyUI 的删除接口。
- Studio 保存的 `task_id` 就是 Inference API 创建响应里的 `task_id`。公开查询接口不返回 `provider` 或 `provider_task_id`。
- 图片原始文件由 ComfyUI 按 `inference_{task_id}` 前缀保存。Studio 通过 Inference API 的签名资产读取，不把签名地址交给浏览器。

## B. 测试记录

通过 QA-A 的图片工作台提交一次，分辨率 `1024x1024`。提示词是指定的红色旧车街景。没有直接向 ComfyUI 或 8090 创建任务。

| 字段 | 值 |
|---|---|
| QA 用户 | QA-A |
| Studio task_id | `d666816e41884782805105aaf2d1f0b8` |
| Inference task_id | `d666816e41884782805105aaf2d1f0b8`。验收当时从局域网访问 8090 返回 403，没有完成已认证查询。随后 104 本机只读查询确认同一 ID，见 E 节 |
| ComfyUI prompt_id | `70ed1822-146b-43e0-a124-7f23be10087a` |
| Provider | 104 本机数据库回读为 `comfyui_h3_image`。公开图片接口不返回该字段，接口输出写的是 `Not exposed by API`。模型名仍是 `MiniMax-H3-Image` |
| 生成文件 | `inference_d666816e41884782805105aaf2d1f0b8_00001_.png`，ComfyUI output 根目录 |
| Studio 文件入口 | `/api/tasks/image/d666816e41884782805105aaf2d1f0b8/file` |
| ComfyUI 文件入口 | `/view`，filename 为上面的文件名，type 为 `output` |
| 文件大小 | 2015453 字节 |
| SHA256 | `903101b67f94cabfa359c73cc9c6ab4a842d68e09548477ff1b4aeefb9c8075b` |

时间：

- Studio 提交：2026-12-04T06:18:57Z，HTTP 202，状态 `queued`。
- ComfyUI `execution_start`：06:18:58Z。
- ComfyUI `execution_success`：06:19:33Z。
- Studio 查询：06:19:34Z，`succeeded`，`file_ready=true`。

删除前，Studio 预览图为 1024×1024。页面文件和下载文件都是 HTTP 200、`image/png`，大小和 SHA256 与 ComfyUI 原文件一致，PNG 头有效。

## C. 用户隔离

| 检查 | 结果 |
|---|---|
| QA-A 能看到自己的图片 | PASS。历史 1 条，就是这条 task_id |
| QA-B 能看到 QA-A 的图片 | PASS，看不到。图片、视频、音乐历史都是 0 条 |
| QA-B 刷新后 | PASS。刷新后仍是 QA-B，图片和音乐工作区都是 0 条，页面没有 QA-A 的 task_id |
| QA-B 查询图片任务和文件 | 都是 404 |
| QA-B 删除 QA-A 的记录 | PASS。`DELETE /api/history/image/{task_id}` 返回 404，`NOT_FOUND`，没有返回成功 |
| 越权删除后 QA-A 的记录 | 仍在。重新登录后图片历史仍是这一条 |

QA-B 删除前后，三个工作区都是 0 条。QA-A 的 Music3 记录 `57e7b93427e746a3bdde5c88fb086888` 没有被这次操作删除。

## D. 删除操作

删除前，QA-A 图片历史有且只有这条测试记录，页面显示「已完成」和预览。

QA-A 在图片卡片上点击一次「删除这条记录」。

| 项 | 结果 |
|---|---|
| 删除响应 | HTTP 204，没有响应正文 |
| 删除时间 | 2026-12-04T06:29:03Z |
| 删除后页面 | 「当前 0 条记录」，不再显示该 task_id |
| 删除后历史接口 | 图片历史 0 条 |
| Studio 再查该任务 | 404，`NOT_FOUND` |
| 刷新后 | 图片工作区仍是 0 条，接口仍不包含该 task_id |
| 音乐历史 | 仍是 1 条，原 Music3 任务仍显示「已完成」 |

没有使用 SQL，没有调用 8090 或 ComfyUI 的删除接口，没有清空工作区。

## E. 上游保留

| 检查 | 结果 |
|---|---|
| ComfyUI prompt | PASS。删除后 `/history/{prompt_id}` 仍是 `success`，输出文件名不变 |
| ComfyUI 原文件 | PASS。删除后 `/view` 返回 200、`image/png`、2015453 字节 |
| SHA256 对比 | PASS。删除后仍是 `903101b67f94cabfa359c73cc9c6ab4a842d68e09548477ff1b4aeefb9c8075b` |
| Inference API 任务 | PASS。104 本机 `GET http://127.0.0.1:8090/v1/images/generations/d666816e41884782805105aaf2d1f0b8` 返回 200。task_id 一致，状态 `succeeded` |
| provider / provider_task_id | PASS。104 本机只读查询 SQLite：`provider` 为 `comfyui_h3_image`，`provider_task_id` 为 `70ed1822-146b-43e0-a124-7f23be10087a`，与删除前看到的 ComfyUI prompt 一致。`error_code` 为 `None` |
| Inference API 原始资产 | PASS。104 本机下载返回 200，`Content-Type` 为 `image/png`，2015453 字节。SHA256 为 `903101b67f94cabfa359c73cc9c6ab4a842d68e09548477ff1b4aeefb9c8075b`，与删除前的 Studio 文件和 ComfyUI 原文件一致 |

删除前，Studio 返回的字节与 ComfyUI 原文件 SHA256 相同。删除后，Studio 再查该任务仍是 404，这是历史记录已经删除后的预期，不表示 Inference API 资产消失。104 本机随后直接从 8090 下载到同一份 PNG。

104 本机只读结果由服务器终端输出提供，接收时间是 2026-12-04 15:18 +08。输出本身没有命令时钟。终端结论是 `FINAL RESULT: PASS`。输出没有包含 API Key 或完整签名地址。局域网访问 8090 仍会返回 403 `NETWORK_DENIED`，那次限制没有被改写成查询成功。

## 分项状态

| 检查 | 状态 |
|---|---|
| 用户历史隔离 | PASS |
| 刷新后仍隔离 | PASS |
| 越权删除被拒绝 | PASS |
| QA-A 单条删除 | PASS |
| 刷新后删除仍然有效 | PASS |
| QA-B 历史未被改变 | PASS |
| Music3 已验收任务未动 | PASS |
| ComfyUI 任务和原文件保留 | PASS |
| Inference API 任务保留 | PASS |
| Inference API 原资产仍可下载 | PASS |
| 服务 PID 未变 | 未验证 |

验收结束时，8088、8189、8190、8191 的只读健康检查仍返回 200。8090 仍返回 403，说明进程还在应答。没有重启这些服务。

## F. 最终结论

PASS

用户隔离、越权删除保护、QA-A 单条历史删除、刷新后的删除结果、QA-B 历史、Music3 已验收任务、ComfyUI prompt 和原文件都已通过。104 本机只读检查确认 Inference API 任务 `d666816e41884782805105aaf2d1f0b8` 仍是 `succeeded`，数据库中的 `provider_task_id` 仍是 `70ed1822-146b-43e0-a124-7f23be10087a`，原始 PNG 仍可下载且 SHA256 与删除前一致。

服务 PID 没有删除前基线，仍是未验证。这不影响本次核心结论。没有重启服务，也没有把 PID 未变写成 PASS。
