"""`agent-registry keys` komutları."""

from __future__ import annotations

import stat

from agent_registry import cli


def test_generate_writes_a_private_and_public_key(tmp_path, capsys):
    assert cli.main(["keys", "generate", "--kid", "k1", "--dir", str(tmp_path)]) == 0

    private_path = tmp_path / "k1.key"
    public_path = tmp_path / "k1.pub"
    assert private_path.exists()
    assert public_path.exists()
    assert stat.S_IMODE(private_path.stat().st_mode) == 0o600
    assert "generated k1" in capsys.readouterr().out


def test_generate_refuses_to_overwrite_without_force(tmp_path):
    assert cli.main(["keys", "generate", "--kid", "k1", "--dir", str(tmp_path)]) == 0

    assert cli.main(["keys", "generate", "--kid", "k1", "--dir", str(tmp_path)]) == 2


def test_rotate_requires_a_new_kid(tmp_path):
    cli.main(["keys", "generate", "--kid", "k1", "--dir", str(tmp_path)])

    assert cli.main(["keys", "rotate", "--kid", "k1", "--dir", str(tmp_path)]) == 2
    assert cli.main(["keys", "rotate", "--kid", "k2", "--dir", str(tmp_path)]) == 0
    assert (tmp_path / "k2.pub").exists()


def test_list_prints_kid_and_fingerprint(tmp_path, capsys):
    cli.main(["keys", "generate", "--kid", "k1", "--dir", str(tmp_path)])
    capsys.readouterr()

    assert cli.main(["keys", "list", "--dir", str(tmp_path)]) == 0

    out = capsys.readouterr().out
    assert out.startswith("k1 ")
    assert len(out.split()) == 2
