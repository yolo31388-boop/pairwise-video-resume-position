import pytest
import mobile.videoresume as mod

CASES = [
    ("vrs_periodic_save", (1,)),
    ("vrs_multidevice_merge", (1,)),
    ("vrs_end_threshold", (1,)),
    ("vrs_bitrate_align", (1,)),
    ("vrs_account_store", (1,)),
    ("vrs_recent_resume", (1,)),
    ("load_videoresume", (1,)),
    ("build_videoresume", (1,)),
    ("render_videoresume", (1,)),
    ("validate_videoresume", (1,)),
    ("metrics_videoresume", (1,)),
    ("audit_videoresume", (1,)),
    ("fallback_videoresume", (1,)),
    ("determinism_videoresume", (1,)),
    ("replay_videoresume", (1,)),
]

@pytest.mark.parametrize("fn_name,args", CASES)
def test_contract(fn_name, args):
    fn = getattr(mod, fn_name)
    assert fn(*args) is not None
