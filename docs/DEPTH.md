# 模块与边界

领域 AI/ML / 传统ML。大件包裹需要对应的大格口。模型是K 近邻回归。

## 功能模块

| 模块 | 职责 | 子包 | 核心源码 | 独立验证 |
| --- | --- | --- | --- | --- |
| M1 | 单据接收与隔离 | locker_scans | `src/parcelbank/locker_scans/service.py` `src/parcelbank/locker_scans/contracts.py` | `tests/test_locker_scans.py` |
| M2 | 时点修订与回执切片 | receipt_cutoffs | `src/parcelbank/receipt_cutoffs/service.py` `src/parcelbank/receipt_cutoffs/contracts.py` | `tests/test_receipt_cutoffs.py` |
| M3 | 信号编码与样本分布 | parcel_signals | `src/parcelbank/parcel_signals/service.py` `src/parcelbank/parcel_signals/contracts.py` | `tests/test_parcel_signals.py` |
| M4 | 模型训练和单据估值 | dwell_neighbors | `src/parcelbank/dwell_neighbors/service.py` `src/parcelbank/dwell_neighbors/contracts.py` | `tests/test_dwell_neighbors.py` |
| M5 | 基线回验与拒识 | locker_replay | `src/parcelbank/locker_replay/service.py` `src/parcelbank/locker_replay/contracts.py` | `tests/test_locker_replay.py` |
| M6 | 工位和容量分派 | transfer_cells | `src/parcelbank/transfer_cells/service.py` `src/parcelbank/transfer_cells/contracts.py` | `tests/test_transfer_cells.py` |
| M7 | 渠道会计和历史效果回放 | locker_balance | `src/parcelbank/locker_balance/service.py` `src/parcelbank/locker_balance/contracts.py` | `tests/test_locker_balance.py` |
| M8 | 签发事务、重试与归档 | parcel_handoff | `src/parcelbank/parcel_handoff/service.py` `src/parcelbank/parcel_handoff/contracts.py` | `tests/test_parcel_handoff.py` |
| M9 | 雨量断报口径与逐柜回验 | rain_outage | `src/parcelbank/rain_outage/service.py` | `tests/test_rain_outage.py` |

## 边界复核

| 编号 | 业务或模型后果 | 处理位置 | 验证用例 |
| --- | --- | --- | --- |
| TRAP-31 | 非有限标签会污染拟合 | `src/parcelbank/dwell_neighbors/service.py` | `tests/test_dwell_neighbors.py::test_trap_31_nonfinite_training_target_is_rejected` |
| TRAP-32 | 常量读数导致缩放除零 | `src/parcelbank/parcel_signals/service.py` | `tests/test_parcel_signals.py::test_trap_32_constant_signal_keeps_nonzero_scale` |
| TRAP-37 | 缺失和真实中位数不可混成一类 | `src/parcelbank/parcel_signals/service.py` | `tests/test_parcel_signals.py::test_trap_37_missing_flag_has_its_own_feature` |
| TRAP-41 | 未来修订污染当时计划 | `src/parcelbank/receipt_cutoffs/service.py` | `tests/test_receipt_cutoffs.py::test_trap_41_future_revision_is_not_visible` |
| TRAP-42 | 未成熟标签进训练窗 | `src/parcelbank/receipt_cutoffs/service.py` | `tests/test_receipt_cutoffs.py::test_trap_42_training_label_at_cutoff_is_mature` |
| TRAP-43 | 未知类别静默自动派工 | `src/parcelbank/locker_replay/service.py` | `tests/test_locker_replay.py::test_trap_43_unknown_cohort_cannot_be_automatically_dispatched` |
| TRAP-44 | 空校准桶显示假零 | `src/parcelbank/locker_replay/service.py` | `tests/test_locker_replay.py::test_trap_44_empty_reliability_bins_have_no_fake_zero` |
| TRAP-51 | 相同冻结窗重复拟合漂移 | `src/parcelbank/dwell_neighbors/service.py` | `tests/test_dwell_neighbors.py::test_trap_51_retraining_same_frozen_window_is_reproducible` |
| TRAP-54 | 批推理顺序影响个单结果 | `src/parcelbank/dwell_neighbors/service.py` | `tests/test_dwell_neighbors.py::test_trap_54_batch_order_does_not_change_a_forecast` |
| TRAP-19 | 裁决顺序随输入排序变化 | `src/parcelbank/transfer_cells/service.py` | `tests/test_transfer_cells.py::test_trap_19_priority_is_order_independent` |
| TRAP-23 | 隔离窗边界被重复归档 | `src/parcelbank/receipt_cutoffs/service.py` | `tests/test_receipt_cutoffs.py::test_trap_23_embargo_membership_is_half_open` |
| TRAP-26 | 旧版本覆盖签发 | `src/parcelbank/parcel_handoff/service.py` | `tests/test_parcel_handoff.py::test_trap_26_stale_version_preserves_signed_document` |
| TRAP-61 | 训练与线上估值特征不一致 | `src/parcelbank/rain_outage/service.py` | `tests/test_rain_outage.py::test_rain_free_caliber_trains_and_scores_with_the_same_feature_set` |
| TRAP-62 | 全班弃用雨量丢掉暴雨信号 | `src/parcelbank/rain_outage/service.py` | `tests/test_rain_outage.py::test_system_keeps_rain_for_normal_lockers_and_drops_it_only_where_unavailable` |
| TRAP-63 | 晚到雨量改写当班估值 | `src/parcelbank/receipt_cutoffs/service.py` | `tests/test_rain_outage.py::test_late_rain_revision_does_not_change_the_signed_shift_estimate` |
| TRAP-64 | 断报未回验柜仍占自动额度 | `src/parcelbank/rain_outage/service.py` | `tests/test_rain_outage.py::test_manual_area_holds_without_spending_budget` |
| TRAP-65 | 已签发调拨单丢失原估值口径 | `src/parcelbank/workflow.py` | `tests/test_rain_outage.py::test_signed_document_keeps_the_caliber_used_at_signing` |
