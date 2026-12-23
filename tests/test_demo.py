from tradeguide.demo import main


def test_demo_runs_and_labels_sample_data(capsys):
    assert main() == 0
    out = capsys.readouterr().out
    assert out.startswith("SAMPLE DATA")
    assert "DEMOA" in out and "DEMOB" in out and "DEMOC" in out
