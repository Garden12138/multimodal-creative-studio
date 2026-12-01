# 上游接入

当前接入说明已移到 [Inference API 接入](inference-api-integration.md)。

Studio 不再包含 ComfyUI Provider 或旧的 8089 Native Provider。图片和视频由 Studio 后端调用 multimodal-inference-api 1.0.0 路由，音乐调用 1.1.0 的文生音乐路由。浏览器都不直接访问这些上游。
