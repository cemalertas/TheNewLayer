from tnl import cli


def test_no_args_prints_help_and_returns_2(capsys):
    assert cli.main([]) == 2
    assert "usage: tnl" in capsys.readouterr().err


def test_registered_subcommand_runs(capsys):
    cli.register("ping", "test command", lambda ns: 7)
    assert cli.main(["ping"]) == 7


def test_unknown_subcommand_returns_2():
    assert cli.main(["nope"]) == 2
