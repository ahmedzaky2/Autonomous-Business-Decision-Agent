from tests.test_workflow_and_scenarios import _run_and_wait, _seed
from app.benchmark.runner import run_benchmark


def test_benchmark_compares_workflow_runs():
    files = [
        ("vendor_a", "Northstar Apps", "vendor_a_northstar_proposal.pdf"),
        ("vendor_b", "Helios Digital", "vendor_b_helios_proposal.docx"),
        ("vendor_c", "Vertex Enterprise", "vendor_c_vertex_proposal.pdf"),
    ]
    first = _seed(files)
    second = _seed(files)
    _run_and_wait(first, "workflow")
    _run_and_wait(second, "workflow")
    result = run_benchmark(first, second)
    assert result["agreement"] is True
    assert result["workflow"]["mandatory_failures_detected"] >= 1
