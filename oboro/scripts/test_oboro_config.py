"""oboro_config.py の試験。実行: python3 -m unittest discover -s oboro/scripts -p 'test_*.py'"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("oboro_config.py")


class OboroConfigTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        self.config = Path(self._tmp.name) / "custom" / "config.toml"

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args, config_text=None, use_env=True):
        if config_text is not None:
            self.config.parent.mkdir(parents=True, exist_ok=True)
            self.config.write_text(config_text, encoding="utf-8")
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "")}
        if use_env:
            env["OBORO_CONFIG"] = str(self.config)
        p = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True, env=env)
        return p.returncode, p.stdout, p.stderr

    def test_OBORO_CONFIG_未設定なら_既定の場所を見る(self):
        code, out, _ = self.run_cli("path", use_env=False)
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), str(self.home / ".config" / "oboro" / "config.toml"))

    def test_OBORO_CONFIG_のチルダはホームに展開する(self):
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", ""), "OBORO_CONFIG": "~/x/config.toml"}
        p = subprocess.run([sys.executable, "-I", str(SCRIPT), "path"], capture_output=True, text=True, env=env)
        self.assertEqual(p.stdout.strip(), str(self.home / "x" / "config.toml"))

    def test_設定ファイルがなければ_なしと出し_終了コードは0(self):
        code, out, err = self.run_cli("check")
        self.assertEqual(code, 0, err)
        self.assertIn("状態: なし", out)
        code, out, _ = self.run_cli("get", "org.dir")
        self.assertEqual((code, out), (0, ""))
        code, out, _ = self.run_cli("show", "org")
        self.assertEqual((code, out), (0, ""))

    def test_get_はパスの値の_チルダを展開する(self):
        code, out, err = self.run_cli("get", "org.dir", config_text='[org]\ndir = "~/repo/05_org"\n')
        self.assertEqual(code, 0, err)
        self.assertEqual(out, str(self.home / "repo" / "05_org") + "\n")

    def test_get_は_テンプレートのキーのチルダをそのまま返す(self):
        code, out, _ = self.run_cli("get", "org.memo_template", config_text='[org]\nmemo_template = "m"\n')
        self.assertEqual((code, out), (0, "m\n"))

    def test_get_は_shell_init_を1行ずつ出す(self):
        text = '[org]\nshell_init = ["~/a.zsh", "/b/c.zsh"]\n'
        code, out, err = self.run_cli("get", "org.shell_init", config_text=text)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines(), [str(self.home / "a.zsh"), "/b/c.zsh"])

    def test_キーがなければ_何も出さない(self):
        code, out, _ = self.run_cli("get", "kataribe.output_dir", config_text='[org]\ndir = "~/org"\n')
        self.assertEqual((code, out), (0, ""))

    def test_show_は節のキーを_キー_値_で出す(self):
        text = '[kataribe]\nchar_sources = "~/zips"\n'
        code, out, err = self.run_cli("show", "kataribe", config_text=text)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, f"char_sources = {self.home / 'zips'}\n")

    def test_TOML_の構文が壊れていれば_終了コード1(self):
        code, _, err = self.run_cli("check", config_text="[org\ndir = ")
        self.assertEqual(code, 1)
        self.assertIn("TOML の構文", err)

    def test_表にないキーは_終了コード1で名前を出す(self):
        code, _, err = self.run_cli("check", config_text='[org]\ndir = "~/o"\ndirr = "~/typo"\n')
        self.assertEqual(code, 1)
        self.assertIn("org.dirr", err)

    def test_表にない節は_終了コード1(self):
        code, _, err = self.run_cli("check", config_text='[secrets]\ntoken = "x"\n')
        self.assertEqual(code, 1)
        self.assertIn("[secrets]", err)

    def test_型が違えば_終了コード1(self):
        code, _, err = self.run_cli("check", config_text='[org]\ndir = ["~/o"]\n')
        self.assertEqual(code, 1)
        self.assertIn("org.dir", err)
        code, _, err = self.run_cli("check", config_text='[org]\nshell_init = "~/a.zsh"\n')
        self.assertEqual(code, 1)
        self.assertIn("org.shell_init", err)

    def test_空の値は_終了コード1(self):
        code, _, err = self.run_cli("check", config_text='[destination]\nadr_dir = ""\n')
        self.assertEqual(code, 1)
        self.assertIn("destination.adr_dir", err)

    def test_get_で表にないキーを頼んだら_終了コード1(self):
        code, _, err = self.run_cli("get", "org.dirr", config_text="")
        self.assertEqual(code, 1)
        self.assertIn("表にないキー", err)

    def test_正しい設定は_check_がOKを出す(self):
        text = (
            '# コメント\n[org]\ndir = "~/repo/05_org"\nmemo_dir = "~/repo/05_org/roam"\n'
            'capture_config = "~/dotfiles/doom.d/config.org"\nmemo_template = "m"\nnode_template = "d"\n'
            'shell_init = ["~/.zshrc.d/gcloud.zsh"]\n\n[destination]\nadr_dir = "~/notes/adr"\n\n'
            '[kataribe]\nchar_sources = "~/Documents/kataribe-assets"\noutput_dir = "~/Movies/kataribe"\n\n'
            '[shitate]\ndata_dir = "~/dotfiles/shitate"\n'
        )
        code, out, err = self.run_cli("check", config_text=text)
        self.assertEqual(code, 0, err)
        self.assertIn("検査: OK", out)
        code, out, err = self.run_cli("get", "shitate.data_dir", config_text=text)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, str(self.home / "dotfiles" / "shitate") + "\n")

    def test_エラーの出力にトレースバックを出さない(self):
        code, _, err = self.run_cli("check", config_text="[org\n")
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)

    def test_path_は壊れた設定でもパスを出す(self):
        code, out, err = self.run_cli("path", config_text="[org\n")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), str(self.config))

    def run_without_tomllib(self, *args, config_text=None):
        """tomllib が使えない Python（3.10 以下）を模す。"""
        if config_text is not None:
            self.config.parent.mkdir(parents=True, exist_ok=True)
            self.config.write_text(config_text, encoding="utf-8")
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", ""), "OBORO_CONFIG": str(self.config)}
        code = (
            "import runpy, sys\n"
            "sys.modules['tomllib'] = None\n"
            f"sys.argv = [{str(SCRIPT)!r}, *sys.argv[1:]]\n"
            f"runpy.run_path({str(SCRIPT)!r}, run_name='__main__')\n"
        )
        p = subprocess.run([sys.executable, "-I", "-c", code, *args], capture_output=True, text=True, env=env)
        return p.returncode, p.stdout, p.stderr

    def test_tomllib_がない_Python_でも_設定がなければ_なしと出す(self):
        code, out, err = self.run_without_tomllib("check")
        self.assertEqual(code, 0, err)
        self.assertIn("状態: なし", out)

    def test_tomllib_がない_Python_では_理由を出し_トレースバックを出さない(self):
        code, _, err = self.run_without_tomllib("check", config_text='[org]\ndir = "~/o"\n')
        self.assertEqual(code, 1)
        self.assertIn("Python 3.11 以上", err)
        self.assertNotIn("Traceback", err)

    def test_tomllib_がない_Python_でも_path_は出す(self):
        code, out, err = self.run_without_tomllib("path", config_text="x")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), str(self.config))

    def test_引数がなければ_使い方を出して終了コード1(self):
        code, _, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("使い方", err)


# tomllib（3.11 以上）で設定を読む試験は、3.10 以下では飛ばす。3.10 以下で守るのは下の 3 つ
# （tomllib がないことの伝え方と、path と使い方）。
_NEEDS_TOMLLIB = ("test_path_", "test_tomllib_", "test_引数がなければ")
for _name in list(vars(OboroConfigTest)):
    if _name.startswith("test_") and not _name.startswith(_NEEDS_TOMLLIB):
        setattr(OboroConfigTest, _name, unittest.skipIf(sys.version_info < (3, 11), "tomllib は 3.11 以上")(getattr(OboroConfigTest, _name)))


if __name__ == "__main__":
    unittest.main()
