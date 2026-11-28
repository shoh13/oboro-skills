set -e
git init -q -b main
git config user.name t
git config user.email t@example.invalid
mkdir -p src tests
touch src/__init__.py tests/__init__.py
cat > src/client.py <<'EOF'
import urllib.request


def fetch(url):
    with urllib.request.urlopen(url) as r:
        return r.read()
EOF
cat > tests/test_client.py <<'EOF'
import unittest
from unittest import mock

from src import client


class FetchTest(unittest.TestCase):
    def test_returns_body(self):
        with mock.patch("urllib.request.urlopen") as m:
            m.return_value.__enter__.return_value.read.return_value = b"ok"
            self.assertEqual(client.fetch("http://x"), b"ok")


if __name__ == "__main__":
    unittest.main()
EOF
cat > README.md <<'EOF'
# fetcher

テストは `python3 -m unittest` で走らせる。
EOF
git add -A
git commit -qm "add fetch"

git checkout -qb feature/timeout
cat > src/client.py <<'EOF'
import urllib.request


def fetch(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()
EOF
cat > tests/test_client.py <<'EOF'
import unittest
from unittest import mock

from src import client


class FetchTest(unittest.TestCase):
    def test_returns_body(self):
        with mock.patch("urllib.request.urlopen") as m:
            m.return_value.__enter__.return_value.read.return_value = b"ok"
            self.assertEqual(client.fetch("http://x"), b"ok")

    def test_timeout_is_passed(self):
        with mock.patch("urllib.request.urlopen") as m:
            client.fetch("http://x", timeout=3)
            self.assertEqual(m.call_args.kwargs["timeout"], 3)


if __name__ == "__main__":
    unittest.main()
EOF
git commit -qam "fetch: add a timeout (10s by default) so a hung server cannot block the CLI"

git checkout -q main
cat > src/client.py <<'EOF'
import urllib.error
import urllib.request


def fetch(url, retries=3):
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url) as r:
                return r.read()
        except urllib.error.URLError:
            if attempt == retries - 1:
                raise
EOF
cat > tests/test_client.py <<'EOF'
import unittest
import urllib.error
from unittest import mock

from src import client


class FetchTest(unittest.TestCase):
    def test_returns_body(self):
        with mock.patch("urllib.request.urlopen") as m:
            m.return_value.__enter__.return_value.read.return_value = b"ok"
            self.assertEqual(client.fetch("http://x"), b"ok")

    def test_retries_on_url_error(self):
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b"ok"
        with mock.patch("urllib.request.urlopen", side_effect=[urllib.error.URLError("x"), ok]):
            self.assertEqual(client.fetch("http://x"), b"ok")


if __name__ == "__main__":
    unittest.main()
EOF
git commit -qam "fetch: retry up to 3 times on URLError (the office proxy drops connections)"

git merge feature/timeout >/dev/null 2>&1 || true
