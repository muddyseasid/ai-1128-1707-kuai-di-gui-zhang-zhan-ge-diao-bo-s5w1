from dataclasses import replace

import pytest

from parcelbank.parcel_signals.scaling import compartment_scan_percentile, compartment_scan_scale_for
from parcelbank.parcel_signals.service import describe_slot_occupancy_inputs, encode_compartment_scan, fit_compartment_scan_reference
from parcelbank.settings import COHORTS, SIGNALS


def test_trap_32_constant_signal_keeps_nonzero_scale():
    # TRAP-32
    name, _, minimum, maximum = SIGNALS[1]
    estimate_compartment_scan = compartment_scan_scale_for([minimum] * 10, SIGNALS[1])
    assert estimate_compartment_scan.span > 0
    assert estimate_compartment_scan.position(minimum) == 0
    assert estimate_compartment_scan.position(maximum) > 0
    assert estimate_compartment_scan.lower == minimum == estimate_compartment_scan.upper


def test_trap_37_missing_flag_has_its_own_feature(spillover_sheet_desk, visible):
    # TRAP-37
    ref = spillover_sheet_desk.slot_occupancy_model.compartment_scan_reference
    blank = replace(visible, values=(None, *visible.values[1:]))
    refilled = replace(visible, values=(ref.compartment_scan_scales[0].center, *visible.values[1:]))
    a, b = encode_compartment_scan(ref, blank), encode_compartment_scan(ref, refilled)
    assert a.vector[0] == b.vector[0] == 0
    assert a.vector[3] == 1 and b.vector[3] == 0
    assert SIGNALS[0][0] in a.missing
    assert SIGNALS[0][0] not in b.missing


def test_unknown_group_has_all_zero_one_hot(spillover_sheet_desk, visible):
    ref = spillover_sheet_desk.slot_occupancy_model.compartment_scan_reference
    row = replace(visible, pickup_class='新工业区')
    compartment_scan_vector = encode_compartment_scan(ref, row)
    assert not compartment_scan_vector.slot_occupancy_known_group
    assert compartment_scan_vector.slot_occupancy_group_support == 0
    assert sum(compartment_scan_vector.vector[-len(COHORTS):]) == 0
    assert len(compartment_scan_vector.vector) == len(ref.names)


def test_fit_requires_training_data_only_and_minimum_size(spillover_sheet_desk):
    with pytest.raises(ValueError, match='too_few_training_tickets'):
        fit_compartment_scan_reference([spillover_sheet_desk.compartment_scan_population.slot_occupancy_training[0].compartment_scan])
    for field in describe_slot_occupancy_inputs(spillover_sheet_desk.slot_occupancy_model.compartment_scan_reference)['training_bounds'].values():
        assert field['nonmissing'] <= len(spillover_sheet_desk.compartment_scan_population.slot_occupancy_training)
        assert field['p05'] <= field['center'] <= field['p95']


def test_scale_detects_all_missing_training_column():
    field = SIGNALS[2]
    with pytest.raises(ValueError, match=f'training_signal_empty:{field[0]}'):
        compartment_scan_scale_for([None, None, None], field)


@pytest.mark.parametrize(('cut', 'expected'), [(0, 2), (.25, 5), (.5, 8), (.75, 10), (1, 12)])
def test_percentile_linear_interpolation(cut, expected):
    assert compartment_scan_percentile([8, 12, 2], cut) == expected


def test_counterfactual_preserves_other_feature_coordinates(spillover_sheet_desk, visible):
    compartment_scan_reference = spillover_sheet_desk.slot_occupancy_model.compartment_scan_reference
    original = encode_compartment_scan(compartment_scan_reference, visible)
    changed = encode_compartment_scan(compartment_scan_reference, visible, (0, compartment_scan_reference.compartment_scan_scales[0].center))
    assert changed.vector[0] == 0.0
    assert changed.vector[1:3] == original.vector[1:3]
    assert changed.vector[-3:] == original.vector[-3:]


def test_outside_reference_is_recorded_before_clipping(spillover_sheet_desk, visible):
    compartment_scan_reference = spillover_sheet_desk.slot_occupancy_model.compartment_scan_reference
    row = replace(visible, values=(1e9, visible.values[1], visible.values[2]))
    result = encode_compartment_scan(compartment_scan_reference, row)
    assert result.vector[0] == 5
    assert SIGNALS[0][0] in result.slot_occupancy_out_of_reference


def test_population_counts_reconcile_to_training_and_live(spillover_sheet_desk):
    compartment_check_report = spillover_sheet_desk.compartment_check_signal_summary()
    populations = compartment_check_report['population']
    assert {row['signal'] for row in populations} == {field[0] for field in SIGNALS}
    for row in populations:
        assert sum(row['reference']) == len(spillover_sheet_desk.compartment_scan_population.slot_occupancy_training)
        assert sum(row['current']) == len(spillover_sheet_desk.active_compartment_scans)
        assert row['missing_now'] == row['current'][-1]
        assert row['psi'] >= 0
        assert row['missing_then'] == row['reference'][-1]
    groups = compartment_check_report['cohorts']
    assert sum(row['tickets'] for row in groups.values()) == len(spillover_sheet_desk.active_compartment_scans)
    assert any(row['manual'] for row in groups.values())


def test_population_index_uses_one_frozen_bin_definition():
    from parcelbank.parcel_signals.drift import compartment_scan_cutpoints, compartment_scan_histogram, compartment_scan_population_distance
    slot_occupancy_training = [0, 0, 1, 2, None, 1, 3]
    bins = compartment_scan_cutpoints(slot_occupancy_training)
    clean = compartment_scan_histogram(bins, slot_occupancy_training)
    drifted = compartment_scan_histogram(bins, [None] * len(slot_occupancy_training))
    assert len(clean) == len(drifted)
    assert clean[-1] == 1
    assert drifted[-1] == len(slot_occupancy_training)
    assert compartment_scan_population_distance(clean, clean) == 0
    assert compartment_scan_population_distance(clean, drifted) > .25
    assert compartment_scan_population_distance(clean, [0] * len(clean)) is None
    with pytest.raises(ValueError, match='incompatible'):
        compartment_scan_population_distance(clean, [1])


def test_group_dispersion_uses_shrinkage_and_names_supported_groups(spillover_sheet_desk):
    compartment_check_report = spillover_sheet_desk.compartment_check_signal_summary()
    spread = compartment_check_report['cohorts']
    dispersion = __import__(f'parcelbank.parcel_signals.service', fromlist=['dispersion_report']).dispersion_report(spillover_sheet_desk.compartment_scan_population)
    assert dispersion['support'] == len(spillover_sheet_desk.compartment_scan_population.slot_occupancy_training)
    assert set(dispersion['groups']) == set(spillover_sheet_desk.slot_occupancy_model.compartment_scan_reference.support)
    assert all(0 <= value['value'] < 4 for value in dispersion['groups'].values())
    assert all(value['supported'] for value in dispersion['groups'].values())
    assert dispersion['total_groups'] == len({pair.compartment_scan.pickup_class for pair in spillover_sheet_desk.compartment_scan_population.slot_occupancy_training})


def test_dispersion_refuses_single_row_or_negative_support(spillover_sheet_desk):
    from parcelbank.parcel_signals.dispersion import target_spread
    with pytest.raises(ValueError, match='invalid_spread_support'):
        target_spread(spillover_sheet_desk.compartment_scan_population.slot_occupancy_training, 0)
    with pytest.raises(ValueError, match='insufficient_target_rows'):
        target_spread(spillover_sheet_desk.compartment_scan_population.slot_occupancy_training[:1])


def test_group_effect_reports_counts_and_requires_live_rows(spillover_sheet_desk):
    from parcelbank.dwell_neighbors.service import spot_effect
    chosen = next(iter(spillover_sheet_desk.active_compartment_scans.values())).pickup_class
    compartment_check_report = spot_effect(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.active_compartment_scans.values(), chosen)
    assert compartment_check_report['chosen'] == chosen
    assert sum(item['rows'] for item in compartment_check_report['groups']) == len(spillover_sheet_desk.active_compartment_scans)
    assert all(item['rows'] > 0 for item in compartment_check_report['groups'])
    with pytest.raises(ValueError, match='too_few_spot_rows'):
        spot_effect(spillover_sheet_desk.slot_occupancy_model, list(spillover_sheet_desk.active_compartment_scans.values())[:2], chosen)
