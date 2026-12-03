import numpy as np

from sim_review.app_guidance import CrowdNotices, make_routes


def toy_pitch():
    # Two physically registered thresholds, approached via 3 adjacent pitch nodes.
    start=2
    src=np.array([0,1,1,2])
    dst=np.array([1,0,2,1])
    pitch=dict(points=np.zeros((3,2)), exit_index=np.array([0,1]),
               edges=(src,dst,np.ones(4),np.array([0,2]),np.array([0,1]),np.array([0,1]),np.ones(2)))
    field=np.array([[2.,20.,3.,4.,5.]])
    parent=np.array([[-1,-1,0,2,3]])
    return pitch,start,field,parent


def test_gate_specific_path_reaches_the_recommended_threshold():
    costs,parents,landing,original=make_routes(*toy_pitch())
    assert original.tolist()==[[0,0,0]]
    for gate in range(2):
        c=3
        while c>=2:
            nxt=parents[gate,c]
            assert costs[gate,nxt]<costs[gate,c]
            c=nxt
        assert landing[c]==gate
        assert costs[gate,c]>0  # a sector exit is not a transport destination


def test_optional_message_changes_only_accepting_spectators():
    cases=[CrowdNotices(*toy_pitch(),8,enabled) for enabled in (True, False)]
    ids=np.arange(8)
    cell=np.full(8,2)
    endpoint=np.zeros(8,int)
    for case in cases:
        aim=np.full(8,-1)
        case.accepts[:]=ids%2==0
        case.update(10.,ids,cell,endpoint,aim,np.zeros(8),np.zeros((8,2),int))
        case.update(20.,ids,cell,endpoint,aim,np.zeros(8),np.zeros((8,2),int))
    assert cases[0].summary()["unique_recipients"]==8
    assert cases[0].summary()["accepted"]==4
    assert np.all(cases[0].notice_time==10.)
    assert np.all(cases[0].chosen[::2]==1)
    assert cases[1].summary()["unique_recipients"]==0
    assert cases[1].summary()["accepted"]==0
