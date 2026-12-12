# 测试依赖的服务

测试需要以下服务。运行测试前启动，测试结束后停止：

- 启动：`{{启动命令，例如 docker compose -f compose.test.yml up -d}}`
- 停止：`{{停止命令，例如 docker compose -f compose.test.yml down}}`

测试连接这些真实服务，不用 Mock 代替。服务启动失败时，告知用户，不要跳过依赖它的测试。
