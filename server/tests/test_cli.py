from tnl import cli


def test_tnl_without_arguments_dispatches_to_serve(monkeypatch):
    cli._load_command_modules()
    seen = []

    def stub(namespace):
        seen.append(namespace)
        return 5

    real = cli._commands["serve"]
    monkeypatch.setitem(cli._commands, "serve", cli._Command(real.help, stub, real.configure))
    assert cli.main([]) == 5
    assert [(ns.command, ns.port, ns.no_worker) for ns in seen] == [("serve", None, False)]


def test_no_args_without_a_serve_command_prints_usage(monkeypatch, capsys):
    cli._load_command_modules()
    monkeypatch.delitem(cli._commands, "serve")
    assert cli.main([]) == 2
    assert "usage: tnl" in capsys.readouterr().err


def test_registered_subcommand_runs(capsys):
    cli.register("ping", "test command", lambda ns: 7)
    assert cli.main(["ping"]) == 7


def test_unknown_subcommand_returns_2():
    assert cli.main(["nope"]) == 2
