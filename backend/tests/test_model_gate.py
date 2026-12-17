from app.modules.model_mgmt import gate


def test_gate_keeps_previous_model_for_inferior_or_incomparable_candidate():
    assert gate(14, 8, has_active=True)
    assert gate(7, None, has_active=True)
    assert gate(16, None)
    assert gate(8, 8, has_active=True) is None
    assert gate(8, None) is None
