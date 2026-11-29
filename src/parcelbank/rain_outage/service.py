"""雨量断报：逐柜决定是否弃用雨量口径。

断报窗口内, 部分柜区的 ``rain_mm`` 读数不可用。全班一刀切弃用雨量会让估值口径统一、
便于横向比较, 但正常柜会丢掉暴雨对取件等待的信号; 全班保留雨量又无法为断报柜估值。
因此由系统按片区(柜)分别做与训练同口径的小样本回验, 决定每个柜继续用哪个口径:

* ``rain`` —— 该柜的雨量口径通过回验且不劣于无雨量口径, 继续带雨量估值;
* ``rain_free`` —— 雨量口径不可用或未通过回验, 而训练/估值一致的无雨量口径通过;
* ``manual_when_outage`` —— 两条口径都没通过回验, 断报条件下转人工, 不占自动调拨额度。

两条口径必须各用同一套特征定义训练与估值:
``RAIN`` 用全部信号; ``rain_free`` 用 ``settings.RAIN_FREE_SIGNAL_INDICES``。
不允许"训练用雨量、线上把雨量当缺失"的混合口径。
"""
from dataclasses import dataclass

from ..locker_replay.validation import summarize
from ..dwell_neighbors.service import estimate_compartment_scan_batch
from ..settings import RAIN_FREE_SIGNAL_INDICES, RAIN_OUTAGE_HOLDOUT_MIN, RAIN_OUTAGE_WORSE_RATIO, SIGNALS

RAIN = tuple(range(len(SIGNALS)))
RAIN_FREE = tuple(RAIN_FREE_SIGNAL_INDICES)


@dataclass(frozen=True, slots=True)
class RainOutageDecision:
    locker_bank: str
    status: str                 # rain / rain_free / manual_when_outage
    chosen_indices: tuple[int, ...]
    reason: str
    outage: bool
    rain_backcheck: dict
    rain_free_backcheck: dict

    @property
    def caliber(self):
        return {'rain': 'with_rain', 'rain_free': 'rain_free', 'manual_when_outage': 'manual'}[self.status]

    def serialize(self):
        return {
            'area': self.locker_bank, 'status': self.status, 'caliber': self.caliber,
            'signals': list(self.chosen_indices), 'reason': self.reason, 'outage': self.outage,
            'rain_backcheck': self.rain_backcheck, 'rain_free_backcheck': self.rain_free_backcheck,
        }


def _scored(model, holdout):
    if not holdout:
        return _metrics(summarize(()))
    estimates = estimate_compartment_scan_batch(model, (pair.compartment_scan for pair in holdout))
    return _metrics(summarize([(pair.target, estimate) for pair, estimate in zip(holdout, estimates, strict=True)]))


def _metrics(summary):
    return {'count': summary.count, 'model_loss': summary.slot_occupancy_error,
            'baseline_loss': summary.slot_occupancy_baseline_error}


def _beats_baseline(metrics):
    return (metrics['count'] >= RAIN_OUTAGE_HOLDOUT_MIN
            and metrics['model_loss'] is not None
            and metrics['baseline_loss'] is not None
            and metrics['model_loss'] <= metrics['baseline_loss'] * RAIN_OUTAGE_WORSE_RATIO)


def _decide(rain_metrics, rain_free_metrics, outage):
    if outage:
        # 断报柜: 雨量不可用, 只能走无雨量口径; 未通过回验则转人工。
        if _beats_baseline(rain_free_metrics):
            return 'rain_free', RAIN_FREE, 'rain_unavailable_rain_free_valid'
        return 'manual_when_outage', (), 'rain_unavailable_no_valid_caliber'
    # 正常柜: 只要雨量口径通过回验就保留, 不因"全班统一好比较"而丢掉暴雨信号。
    if _beats_baseline(rain_metrics):
        return 'rain', RAIN, 'rain_caliber_kept'
    if _beats_baseline(rain_free_metrics):
        return 'rain_free', RAIN_FREE, 'rain_caliber_failed_rain_free_valid'
    return 'rain', RAIN, 'rain_caliber_kept_global_review'


def assess_area(locker_bank, rain_model, rain_free_model, holdout, outage=False):
    """同一冻结留出窗、两条独立口径回验一个柜区。

    模型分别用各自口径在全量训练窗拟合, 与线上估值使用同一套特征定义; 按柜切分
    留出样本只影响决策样本, 不改变特征口径。
    """
    rain_metrics = _scored(rain_model, [pair for pair in holdout if pair.compartment_scan.locker_bank == locker_bank])
    rain_free_metrics = _scored(rain_free_model, [pair for pair in holdout if pair.compartment_scan.locker_bank == locker_bank])
    status, indices, reason = _decide(rain_metrics, rain_free_metrics, outage)
    return RainOutageDecision(locker_bank, status, indices, reason, outage, rain_metrics, rain_free_metrics)


def detect_outage(active_compartment_scans):
    """断报柜区: 有在途单据且该区所有在途单据都拿不到雨量读数。"""
    areas = {}
    for row in active_compartment_scans:
        areas.setdefault(row.locker_bank, []).append(row.values[2] if len(row.values) > 2 else None)
    return frozenset(area for area, readings in areas.items() if readings and all(value is None for value in readings))


def assess_population(training, holdout, rain_model, rain_free_model, outage_areas=frozenset()):
    areas = sorted({pair.compartment_scan.locker_bank for pair in training}
                   | {pair.compartment_scan.locker_bank for pair in holdout}
                   | set(outage_areas))
    decisions = {area: assess_area(area, rain_model, rain_free_model, holdout, area in outage_areas) for area in areas}
    return decisions


def serialize_decisions(decisions, declared_outage):
    return {
        'declared_outage': sorted(declared_outage),
        'areas': {area: decision.serialize() for area, decision in sorted(decisions.items())},
        'manual': sorted(area for area, decision in decisions.items() if decision.status == 'manual_when_outage'),
        'rain_free': sorted(area for area, decision in decisions.items() if decision.status == 'rain_free'),
        'rain': sorted(area for area, decision in decisions.items() if decision.status == 'rain'),
    }
