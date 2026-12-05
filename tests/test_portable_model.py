"""The fitted pair models are stored as plain numbers (models/pair_*.json) and evaluated with
numpy, so that the service does not depend on one scikit-learn version. These tests hold that
reader to scikit-learn's own answers, and the demo catalogue to the numbers in the documents."""
import json

import numpy as np
import pytest

from samesame import ptier

from conftest import ROOT

DOCUMENTED = {"listings": 7547, "products": 287, "variants": 4062, "reviews_product": 34, "reviews_variant": 1379}


@pytest.mark.parametrize("vertical", ["hotel", "sightseeing"])
def test_model_file_reproduces_what_training_recorded(vertical):
    model = ptier.load_model(ROOT / "models", vertical)              # loading already runs the self check
    recorded = json.loads((ROOT / "models" / f"pair_{vertical}.json").read_text(encoding="utf-8"))["self_check"]
    X = np.asarray(recorded["X"], dtype=np.float32)
    assert model.self_check() == len(X) >= 32
    assert np.array_equal(model.raw(X), recorded["raw"])             # the tree sums, bit for bit
    assert min(recorded["score"]) < 0.01 and max(recorded["score"]) > 0.99      # the check rows span the range
    one_by_one = np.concatenate([model.score(X[i:i + 1]) for i in range(len(X))])
    assert np.array_equal(model.score(X), one_by_one)                # batch size does not change an answer
    assert model.score(X[:0]).shape == (0,) and model.proba(X[:0]).shape == (0,)
    assert np.all(np.diff(model.proba(X)) >= 0)                      # rows are stored by rising score
    with pytest.raises(ValueError):
        model.score(X[:, :5])                                        # the wrong number of features is refused


def test_the_demo_catalogue_is_the_one_in_the_documents(engine):
    stats = engine.stats()
    assert {k: stats[k] for k in DOCUMENTED} == DOCUMENTED           # the numbers on the demo screens and in the video


def test_a_freshly_fitted_model_survives_the_export():
    pytest.importorskip("sklearn")                                   # fitting needs scikit-learn; serving does not
    rng = np.random.default_rng(3)
    n, d = 2400, len(ptier.FEATURES)
    X = rng.random((n, d)).astype(np.float32)
    X[:, 7] = np.where(rng.random(n) < 0.2, -1.0, X[:, 7] * 3)       # "distance unknown" is a value, as in real pairs
    y = ((X[:, 0] + X[:, 2] + 0.3 * rng.standard_normal(n)) > 1.1).astype(np.int8)
    fitted = ptier.PairModel().fit(X, y, groups=rng.integers(0, 10, n))
    copy = ptier.PortablePairModel(json.loads(json.dumps(ptier.export_portable(fitted, X))))
    assert copy.self_check() == 64
    fresh = rng.random((500, d)).astype(np.float32)
    fresh[::7, 3] = np.nan                                           # a missing value takes the direction the tree stored
    assert np.array_equal(fitted.score(fresh), copy.score(fresh))    # scikit-learn and the numpy reader agree exactly
    assert np.allclose(fitted.proba(fresh), copy.proba(fresh), rtol=0, atol=1e-12)
    assert (copy.t_high, copy.t_low, copy.t_block) == (fitted.t_high, fitted.t_low, fitted.t_block)
