from collections import defaultdict

from ..dwell_neighbors.service import estimate_compartment_scan_batch
from ..settings import COHORTS, TARGET_MAX, MIN_GROUP, CLASSIFIER
from .contracts import CompartmentCheckReport, CompartmentCheck
from .validation import slot_occupancy_calibration_bins, slot_occupancy_metric_name, summarize


def replay_spillover_sheet(slot_occupancy_fit, compartment_check_holdout):
    estimates = estimate_compartment_scan_batch(slot_occupancy_fit, (example.compartment_scan for example in compartment_check_holdout))
    all_pairs = []
    groups = defaultdict(list)
    for example, slot_occupancy in zip(compartment_check_holdout, estimates, strict=True):
        actual_estimate = (example.target, slot_occupancy)
        all_pairs.append(actual_estimate)
        groups[example.compartment_scan.pickup_class].append(actual_estimate)
    combined = summarize(all_pairs)
    acceptable = combined.count >= 16 and combined.slot_occupancy_error <= combined.slot_occupancy_baseline_error * 1.05
    reason = ('backcheck_ok' if acceptable else 'holdout_too_small' if combined.count < 16
              else 'baseline_better')
    if acceptable and CLASSIFIER and len({actual for actual, _ in all_pairs}) < 2:
        acceptable, reason = False, 'holdout_single_class'
    return CompartmentCheckReport(combined, {group: summarize(groups[group]) for group in COHORTS},
                     slot_occupancy_calibration_bins(all_pairs), acceptable, reason, slot_occupancy_metric_name())


def review_slot_occupancy(compartment_scan, slot_occupancy, compartment_check_report, force_manual_reason=None):
    evidence = slot_occupancy.feature_evidence
    group = compartment_check_report.groups.get(compartment_scan.pickup_class)
    reason = None
    requires_review = False
    if force_manual_reason is not None:
        # 断报条件下该柜未通过回验: 当班不得自动调拨, 转人工。
        reason, requires_review = force_manual_reason, True
    elif not evidence.slot_occupancy_known_group or evidence.slot_occupancy_group_support < MIN_GROUP:
        reason, requires_review = 'unknown_or_sparse_cohort', True
    elif len(evidence.missing) >= 2:
        reason, requires_review = 'insufficient_readings', True
    elif len(evidence.slot_occupancy_out_of_reference) >= 2:
        reason, requires_review = 'outlying_signals', True
    elif not compartment_check_report.usable:
        reason = compartment_check_report.reason
    elif group.count >= MIN_GROUP and group.slot_occupancy_error > group.slot_occupancy_baseline_error * 1.25:
        reason = 'local_baseline_better'
    chosen = slot_occupancy.slot_occupancy_baseline if reason else slot_occupancy.value
    band = group.slot_occupancy_error_width if group and group.count >= MIN_GROUP else compartment_check_report.overall.slot_occupancy_error_width
    width = band if band is not None else TARGET_MAX
    lower, upper = max(0.0, chosen - width), min(TARGET_MAX, chosen + width)
    # Blend expected severity with the holdout-based upper scenario.
    slot_occupancy_exposure = .70 * chosen + .30 * upper if reason is None else upper
    return CompartmentCheck(chosen, lower, upper, reason, requires_review, slot_occupancy_exposure)


def compartment_check_register(compartment_scans, slot_occupancys, compartment_check_report):
    result = defaultdict(lambda: {'tickets': 0, 'manual': 0, 'fallback': 0, 'flags': {}})
    for row in compartment_scans:
        decision = review_slot_occupancy(row, slot_occupancys[row.key], compartment_check_report)
        group = result[row.pickup_class]
        group['tickets'] += 1
        if decision.requires_review:
            group['manual'] += 1
        if decision.fallback is not None:
            group['fallback'] += 1
            group['flags'][decision.fallback] = group['flags'].get(decision.fallback, 0) + 1
    return dict(result)


def locker_transfer_log_eligibility(compartment_check_report):
    reasons = []
    if not compartment_check_report.usable:
        reasons.append(compartment_check_report.reason)
    if compartment_check_report.overall.count < 16:
        reasons.append('holdout_under_sixteen')
    if compartment_check_report.overall.slot_occupancy_error > compartment_check_report.overall.slot_occupancy_baseline_error:
        reasons.append('model_worse_than_historical_baseline')
    if any(group.count < MIN_GROUP for group in compartment_check_report.groups.values()):
        reasons.append('cohort_support_incomplete')
    return {'blocked': bool(reasons), 'reasons': reasons, 'metric': compartment_check_report.metric,
            'count': compartment_check_report.overall.count, 'model_loss': compartment_check_report.overall.slot_occupancy_error,
            'baseline_loss': compartment_check_report.overall.slot_occupancy_baseline_error}
