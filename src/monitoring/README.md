# 试点监控与备份

`docker compose --profile monitoring up -d` 启用 PostgreSQL、Redis exporter 和 Prometheus。
采集指标 `pg_up`、`redis_up` 与 `redis_key_size{key="arq:queue"}`；规则见
`alerts.yml`。Prometheus 只在 Compose 内网开放 9090，不附带 Alertmanager
通知渠道。上线值守时需将规则接入团队实际使用的告警接收端。

本机 `tiro-backup.timer` 每天 03:30 调用 `scripts/scheduled-backup-postgres.sh`，
在外置盘目录生成 PostgreSQL custom dump，随后用现有恢复脚本在隔离数据库
验证迁移版本。备份使用临时文件，验证成功后才改为 `.dump`。定时器依赖
Docker 和外置盘已挂载；通过 `systemctl --user list-timers tiro-backup.timer`
及 `journalctl --user -u tiro-backup.service` 查看结果。备份保留策略与异地副本
尚需按试点的数据保留约定配置。

PA 访客版聊天有每浏览器每分钟 10 次、每卡每分钟 200 次限制。每天模型调用
数由 `PA_SHARE_DAILY_MAX_COST_USD / PA_SHARE_RESERVED_COST_USD` 向下取整；
`RESERVED_COST` 必须由实际使用的模型最大输入/输出成本保守配置。这是
预留预算门槛，不等同于供应商账单的精确计量。
