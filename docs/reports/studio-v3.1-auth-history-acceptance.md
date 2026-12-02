# Studio V3.1 认证与个人历史验收

日期：2026-12-02  
范围：本地 mock 测试和本机页面走查。没有连接 104，没有调用真实 GPU，没有修改 Inference API 或 ComfyUI。

## 基线

- 仓库：`Garden12138/multimodal-creative-studio`
- 功能分支：`feature/user-auth-history`
- 分支起点：`a8324a76f95b171bad08ba0702096bdc7392b10b`（`origin/main`，V3.0.0）
- 开始时工作区没有已跟踪文件的修改。未跟踪目录 `multimodal-creative-studio-spec-v1/` 原样保留，没有纳入本次提交。

## 自动化测试

```text
python -m unittest discover -s tests -t .
Ran 68 tests in 3.435s
OK
退出码 0
失败 0
跳过 0
```

V3 收尾时的 52 项测试仍然通过。新增 16 项，覆盖注册、登录、Session、CSRF、限流、用户隔离、删除、导入和旧历史标记。

其余命令退出码都是 0：

| 命令 | 结果 |
|---|---|
| `python -m compileall -q studio app.py tests scripts` | 通过 |
| `node --check studio/history_store.js` | 通过 |
| `bash -n scripts/start.sh` | 通过 |
| `bash -n scripts/stop.sh` | 通过 |
| `bash -n scripts/status.sh` | 通过 |
| `bash -n scripts/lib.sh` | 通过 |
| `git diff --check` | 通过 |

## 删除不影响推理数据

`tests/test_user_history.py` 在同一次删除操作前后检查了四件事：

- 删除单条、清空一个工作区和清空全部历史时，包住 `InferenceClient` 的探针没有被调用。
- 假的上游传输层没有新增请求，也没有任何 `DELETE` 方法。
- 事先放在临时目录里的假生成文件哈希不变，文件还在。
- 删除 SQL 只出现在 `studio/accounts.py`，并且带 `user_id = ?`。该文件不引用推理客户端，也不做文件删除。

另外，上游任务已经创建但 Studio 写库失败时，接口返回 `HISTORY_SAVE_FAILED` 和任务编号，上游只收到原来的那一次创建请求，没有删除请求。

非本人的任务查询、下载和删除都返回 404。本人清空自己的视频或音乐历史后，图片历史和另一个用户的视频历史仍在。

## 本机页面

在 `127.0.0.1:8098` 用独立的临时用户库打开了页面。8090 没有启动，所以页头显示图片、视频、音乐不可达。这不影响登录。

1. 未登录只看到注册和登录。
2. 注册 `carol` 后进入工作台，页头显示 Carol，当前 0 条记录。视频、图片、音乐三个工作区的原有控件都在：分辨率、文生/图生/首末帧、曲风、歌词、时长和种子。
3. 刷新后仍是 Carol。
4. 退出登录后回到登录页，并显示「已退出登录。」再次刷新不会回到工作台。

同一进程上还用接口确认：未登录不能生成；注册用户的图片历史为空；另一个用户删除一条不存在的记录得到 404；退出后原 Cookie 不能再访问 `/api/auth/me`；数据库里有 Argon2id 哈希，没有明文密码。

没有在浏览器里提交真实生成。删除后的列表消失、文件哈希不变，由上面的 mock 测试证明。
