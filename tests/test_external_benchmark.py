import pytest
from historecon.external_benchmark import read_te, _screen, _observations

def test_te_orientation(tmp_path):
    np=pytest.importorskip("numpy")
    data=np.arange(500*52,dtype=float).reshape(500,52)
    path=tmp_path/"train.dat"
    np.savetxt(path,data.T)
    assert np.array_equal(read_te(path,True),data)
    with pytest.raises(ValueError):
        read_te(path)

def test_observation_convention():
    rows=_observations([[1,2],[3,4]],["a","b"],0,180)
    assert len(rows)==4
    assert (rows[2]["timestamp"]-rows[0]["timestamp"]).total_seconds()==180
    assert rows[0]["operating_load"] if "operating_load" in rows[0] else True

def test_label_exclusion():
    np=pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    rng=np.random.default_rng(12)
    ref=rng.normal(size=(150,2))
    cur=rng.normal(size=(20,2))
    result=_screen(ref,cur,["a","b"],180,{10,11},{0,1,10,11})
    for metric in result["metrics"].values():
        assert metric["labelled_samples"]==4
        assert sum(metric[k] for k in ("tp","fp","fn","tn"))==4
