# BgPicker 即时入库

测试通过并实际发布的 BgPicker rolling 输入可通知 `bgpicker-import.yml`（仅 `main`）。输入只有可选的上游打包运行号，不接受源仓库、任意网址、脚本或包名。通知更新前先独立校验上游测试/版本/散列，并在正式 GitHub 索引验签后只更新两个架构的 `bgpicker-umbriel`。镜像使用现有 R2 校验流程的单包模式；其他包有待修复时拒绝代办，交给正常镜像。

- 首次部署会补查当前已通过测试的输入；重复通知无须重复签名。漏报及过期授权由原六小时轮询接手。
- 本入口只使用现有中央签名、R2 凭据和 `pacman-publish-mirror-retention` 排队锁。它不会运行其他配方、退包逻辑、testing 或清理；共享索引写入会等候已经在运行的任务。
- 上游发布库需单独设置 [BgPicker 通知凭据](https://github.com/shaklow/bgpicker/blob/umbriel-arm64/packaging/arch/USAGE.md)。普通跨仓 GITHUB_TOKEN 不足。若需手动补发：在软件源 Actions 选 **Import tested BgPicker only**，选 `main` 并运行；留空上游运行号会检查最新输入。
