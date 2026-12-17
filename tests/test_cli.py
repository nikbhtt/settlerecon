import json

from settlerecon.cli import main


def test_exit_codes_and_formats(example, tmp_path, capsys, write):
    s, b = example
    assert main([str(s), str(b), "--as-of", "2026-12-16"]) == 1
    out = capsys.readouterr().out
    assert "Money at risk" in out and "setl_DEC10" in out
    j = tmp_path / "r.json"
    assert main([str(s), str(b), "--as-of", "2026-12-16", "--format", "json", "--out", str(j)]) == 1
    data = json.loads(j.read_text())
    assert data["at_risk"] == "55027.42" and len(data["matches"]) == 11
    assert main([str(s), str(b), "--as-of", "2026-12-16", "--format", "csv", "--fail-on", "critical"]) == 1


def test_rules_file_and_clean_exit(write):
    s = write("s.csv", "Settlement ID,Settled At,UTR,Gross,Fee,Tax,Net,Method\nA,2026-12-01,UTIB000000001,1000,30,5.40,964.60,amex\n")
    b = write("b.csv", "Date,Narration,Ref,Credit\n2026-12-02,NEFT CR RAZORPAY,UTIB000000001,964.60\n")
    assert main([str(s), str(b), "--as-of", "2026-12-10"]) == 1          # 3% > default 2%
    rules = write("r.json", '{"mdr": {"amex": 0.03}}')
    assert main([str(s), str(b), "--as-of", "2026-12-10", "--rules", str(rules)]) == 0


def test_bad_input_exit_2(write, tmp_path):
    good = write("b.csv", "Date,Narration,Credit\n2026-12-02,X,1\n")
    assert main([str(write("s.csv", "nope\n1\n")), str(good)]) == 2
    assert main([str(tmp_path / "missing.csv"), str(good)]) == 2
    assert main([str(write("e.csv", "Settlement ID,Settled At,Gross,Fee,Tax,Net\n")), str(good)]) == 2
