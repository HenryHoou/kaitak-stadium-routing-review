import copy
import numpy as np
import pytest
pytest.importorskip('numba')
from contracts.venue import Venue
from m3_state.estimator import StateEstimator


@pytest.mark.parametrize('closed', [False,True])
@pytest.mark.parametrize('limit', [False,True])
def test_compiled_forecast_preserves_reference_equations_and_edge_order(closed,limit):
    venue=Venue();fast=copy.deepcopy(venue);fast.manifest['forecast_backend']='compiled'
    reference=StateEstimator(venue);compiled=StateEstimator(fast)
    rng=np.random.default_rng(15)
    reference.x=rng.uniform(0.,4.,len(reference.x))*reference.area
    for move in reference.rate:reference.rate[move]=float(rng.uniform(0.,10.))
    compiled.x=reference.x.copy();compiled.rate=dict(reference.rate)
    gates=venue.gates[:1] if closed else []
    assert np.allclose(reference.forecast(gates,limit_connectors=limit),
        compiled.forecast(gates,limit_connectors=limit),atol=1e-9,rtol=0.)
    assert np.array_equal(reference.x,compiled.x)
