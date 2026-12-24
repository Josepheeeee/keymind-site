"""使用临时目录和虚构模型验证启动器，不联网、不启动常驻服务。"""
import hashlib
import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo import start_local as launcher


def fingerprint(data):
    return len(data), hashlib.sha256(data).hexdigest()


def package(symlink=False):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w:bz2') as archive:
        for name in [*launcher.FILES, '../../outside', 'examples/clip.wav', 'script.sh']:
            item = tarfile.TarInfo(f'{launcher.MODEL}/{name}')
            content = name.encode()
            if symlink and name == 'tokens.txt':
                item.type = tarfile.SYMTYPE
                item.linkname = '../outside'
                content = b''
            item.size = len(content)
            archive.addfile(item, io.BytesIO(content))
    return data.getvalue()


class LauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.base = self.root / 'models'
        self.sample = package()
        self.archive = self.root / 'test.tar.bz2'
        self.archive.write_bytes(self.sample)
        files = {name: fingerprint(name.encode()) for name in launcher.FILES}
        for mocker in [patch.object(launcher, 'FILES', files),
                       patch.object(launcher, 'ARCHIVE', fingerprint(self.sample))]:
            mocker.start()
            self.addCleanup(mocker.stop)

    @patch('urllib.request.urlopen', side_effect=AssertionError('禁止联网'))
    def test_offline_cache_and_repair(self, _):
        folder = launcher.prepare(self.base, self.archive)
        self.assertEqual({p.name for p in folder.iterdir()}, set(launcher.FILES))
        self.assertFalse((self.base / 'outside').exists())
        self.assertEqual(launcher.prepare(self.base), folder)
        tokens = folder / 'tokens.txt'
        tokens.write_bytes(b'X' * tokens.stat().st_size)
        self.assertFalse(launcher.valid_cache(folder))
        launcher.prepare(self.base, self.archive)
        self.assertTrue(launcher.valid_cache(folder))

    def test_broken_archive_keeps_existing_files(self):
        folder = launcher.prepare(self.base, self.archive)
        self.archive.write_bytes(self.sample[:-1])
        with self.assertRaises(ValueError):
            launcher.prepare(self.base, self.archive)
        self.assertTrue(launcher.valid_cache(folder))
        self.assertEqual(list(self.base.iterdir()), [folder])

    def test_no_links(self):
        sample = package(symlink=True)
        self.archive.write_bytes(sample)
        with patch.object(launcher, 'ARCHIVE', fingerprint(sample)):
            with self.assertRaises(ValueError):
                launcher.prepare(self.base, self.archive)
        self.assertFalse((self.base / launcher.MODEL).exists())

    @patch('urllib.request.urlopen')
    def test_download_once_then_cache(self, download):
        download.return_value = io.BytesIO(self.sample)
        with patch.object(launcher, 'cache_base', return_value=self.base), \
                patch.object(sys, 'argv', ['start_local.py', '--prepare-only', '--port', '8888']):
            launcher.main()
            launcher.main()
        download.assert_called_once_with(launcher.URL, timeout=45)


if __name__ == '__main__':
    unittest.main()
