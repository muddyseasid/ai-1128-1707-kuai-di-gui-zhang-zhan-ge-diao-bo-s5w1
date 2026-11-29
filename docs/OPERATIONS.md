# 签发和排查

1. `GET /api/inbox` 确认隔离原因，`GET /api/model/backcheck` 检查历史表现。
2. 雨量断报时先看 `GET /api/model/rain-outage`：`declared_outage` 是自动识别的断报柜区（该区在途单据全部缺雨量读数），`rain` / `rain_free` / `manual` 是系统为每个柜选的口径。需要人工指定断报区时，可在构造 `SpilloverSheetDesk(rain_outage_areas=...)` 时覆盖自动识别。转人工的柜在计划里为 `held`，原因 `rain_outage_unverified`，不占额度。
3. `GET /api/plan` 获取待签发计划。在候补和留置中抽查单据去向，核对 `opening = used + remaining + reserved`。每行带 `caliber` 和 `rain_outage`，详情页显示该柜实际使用的读数与派生特征。
4. 按预览内容原样提交 `budget` 和 `document`，把读到的登记 `version` 填入 `expected_version`。`operator` 填当班签发人。重新提交同一份计划返回原版本和 `replay=true`，使用旧台账请求签发另一份计划返回 409。
5. `GET /api/releases/版本号` 读取实际落库结果；`caliber` 随计划一并归档，事后仍可查原估值口径。生成 CSV 可用 `docker compose exec -T app python -m parcelbank.cli plan --export /tmp/plan.csv`。导出包含签发范围外的候补和留置行。
6. 晚到雨量补录不进入当班冻结窗；只有新冻结窗重算才采用。
7. `docker compose down` 停止服务。卷 `register` 保留签发版本，本地服务监听环回地址，适合演练和评测。
