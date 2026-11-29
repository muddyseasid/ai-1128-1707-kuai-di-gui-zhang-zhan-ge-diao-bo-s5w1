from dataclasses import replace
from math import isfinite

import pytest

from parcelbank.dwell_neighbors.service import fit, estimate_compartment_scan, estimate_compartment_scan_batch
from parcelbank.settings import CLASSIFIER, SIGNALS, TARGET_MAX


def test_trap_54_batch_order_does_not_change_a_forecast(spillover_sheet_desk):
    # TRAP-54
    live = list(spillover_sheet_desk.active_compartment_scans.values())
    forward = estimate_compartment_scan_batch(spillover_sheet_desk.slot_occupancy_model, live)
    reverse = {p.key: p.value for p in estimate_compartment_scan_batch(spillover_sheet_desk.slot_occupancy_model, reversed(live))}
    for compartment_scan, result in zip(live, forward, strict=True):
        direct = estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, compartment_scan)
        assert result.key == compartment_scan.key
        assert result.value == pytest.approx(reverse[compartment_scan.key])
        assert result.value == pytest.approx(direct.value)


def test_effects_are_one_measurement_at_a_time(spillover_sheet_desk, visible):
    result = estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, visible, attribution=True)
    assert set(label for label, _ in result.effects) == {row[1] for row in SIGNALS}
    magnitudes = [abs(delta) for _, delta in result.effects]
    assert magnitudes == sorted(magnitudes, reverse=True)
    assert all(isfinite(delta) for delta in magnitudes)


def test_model_outcomes_in_declared_units(spillover_sheet_desk):
    outputs = estimate_compartment_scan_batch(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.active_compartment_scans.values())
    assert all(0 <= item.value <= TARGET_MAX for item in outputs)
    assert len({round(item.value, 5) for item in outputs}) >= 3
    assert all(0 <= item.slot_occupancy_baseline <= TARGET_MAX for item in outputs)


def test_empty_inputs_do_not_pass_to_estimator(spillover_sheet_desk):
    assert estimate_compartment_scan_batch(spillover_sheet_desk.slot_occupancy_model, []) == ()
    with pytest.raises(ValueError, match='insufficient_fit_history'):
        fit(spillover_sheet_desk.compartment_scan_population.slot_occupancy_training[:2])


def test_trap_31_nonfinite_training_target_is_rejected(spillover_sheet_desk):
    # TRAP-31
    compartment_scan_history = list(spillover_sheet_desk.compartment_scan_population.slot_occupancy_training[:80])
    sample = compartment_scan_history[0]
    compartment_scan_history[0] = replace(sample, pickup_confirmation=replace(sample.pickup_confirmation, value=float('nan')))
    with pytest.raises(ValueError, match='outcome_outside_target'):
        fit(compartment_scan_history)


def test_unknown_cohort_falls_back_to_pooled_value(spillover_sheet_desk, visible):
    watch = replace(visible, pickup_class='未纳入校验类别')
    result = estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, watch)
    assert result.slot_occupancy_baseline == spillover_sheet_desk.slot_occupancy_model.pooled
    assert not result.feature_evidence.slot_occupancy_known_group


def test_trap_51_retraining_same_frozen_window_is_reproducible(spillover_sheet_desk, visible):
    # TRAP-51
    second = fit(spillover_sheet_desk.compartment_scan_population.slot_occupancy_training)
    first_scored = estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, visible, attribution=True)
    second_scored = estimate_compartment_scan(second, visible, attribution=True)
    assert first_scored.value == pytest.approx(second_scored.value)
    assert second.slot_occupancy_training_size == spillover_sheet_desk.slot_occupancy_model.slot_occupancy_training_size
    assert second.compartment_scan_reference.compartment_scan_scales == spillover_sheet_desk.slot_occupancy_model.compartment_scan_reference.compartment_scan_scales


def test_probe_keeps_units_and_respects_contract(spillover_sheet_desk, spillover_sheet_eligible):
    from parcelbank.dwell_neighbors.service import slot_occupancy_sensitivity
    result = slot_occupancy_sensitivity(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_eligible)
    assert result['base'] == estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_eligible).value
    assert result['key'] == spillover_sheet_eligible.key
    for series, (_, name, low, high), measured in zip(result['signals'], SIGNALS, spillover_sheet_eligible.values, strict=True):
        assert series['signal'] == name
        if measured is None:
            assert not series['samples']
            assert series['swing'] is None
            continue
        assert len(series['samples']) == 4
        for sample in series['samples']:
            assert low <= sample['value'] <= high
            assert 0 <= sample['forecast'] <= TARGET_MAX
            assert sample['shift'] == pytest.approx(sample['forecast'] - result['base'], abs=1e-5)


@pytest.mark.parametrize('fraction', [-1, 0, .51, float('nan')])
def test_probe_rejects_out_of_contract_perturbation(spillover_sheet_desk, spillover_sheet_eligible, fraction):
    from parcelbank.dwell_neighbors.service import slot_occupancy_sensitivity
    with pytest.raises(ValueError, match='invalid_perturbation_fraction'):
        slot_occupancy_sensitivity(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_eligible, (fraction,))


def test_worst_case_list_never_claims_cases_where_baseline_was_better(spillover_sheet_desk):
    from parcelbank.dwell_neighbors.service import worst_cases
    results = worst_cases(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.compartment_scan_population.compartment_check_holdout)
    assert len(results) <= 6
    assert all(row['miss'] > 0 for row in results)
    assert [row['miss'] for row in results] == sorted((row['miss'] for row in results), reverse=True)
    assert all(row['miss'] == round(abs(row['residual']), 3) for row in results)
    with pytest.raises(ValueError, match='invalid_failure_limit'):
        worst_cases(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.compartment_scan_population.compartment_check_holdout, 0)


def test_no_fabricated_spot_group_is_accepted(spillover_sheet_desk):
    from parcelbank.dwell_neighbors.service import spot_effect
    from parcelbank.dwell_neighbors.spotcheck import group_effect
    with pytest.raises(ValueError, match='unknown_spot_group'):
        group_effect(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.active_compartment_scans.values(), '不存在的分类')
    compartment_check_report = spot_effect(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.active_compartment_scans.values(), next(iter(spillover_sheet_desk.active_compartment_scans.values())).pickup_class)
    assert all(isinstance(item['mean_shift'], float) for item in compartment_check_report['groups'])
