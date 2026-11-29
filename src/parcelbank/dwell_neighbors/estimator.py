from sklearn.neighbors import KNeighborsRegressor


def fit_slot_occupancy_estimator(features, pickup_confirmation_outcomes):
    if features.ndim != 2 or len(features) != len(pickup_confirmation_outcomes):
        raise ValueError('misaligned_training_rows')
    slot_occupancy_estimator = KNeighborsRegressor(n_neighbors=13, weights='distance', p=1)
    slot_occupancy_estimator.fit(features, pickup_confirmation_outcomes)
    return slot_occupancy_estimator
