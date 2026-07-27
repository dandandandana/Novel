# Generator Specs

本目录保存可检索、可选择、可版本化的 Generator 长期执行规范。每次任务的 `generator_input`、骨架稿、渲染稿、coverage 与验证报告只写入对应作品的 `runtime/current-task/`，不得进入本目录或正式索引。

`active/global/` 保存跨作品基础协议；作品或世界线覆盖应放入 `stories/<story_id>/system-overrides/generator/` 并由该作品 `module-map.yaml` 显式选择。`deprecated/` 不参与默认选择。
