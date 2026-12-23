"""在用户缓存中准备 Python 3.12 独立环境，复用本机识别启动器。"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import venv

HERE = Path(__file__).resolve().parent
PINS = HERE / 'requirements.txt'


def ready(python, requirements):
    if not python.is_file():
        return False
    check = """
import sys
from importlib.metadata import version
import numpy, onnxruntime
assert sys.prefix != sys.base_prefix and sys.version_info[:2] == (3, 12)
for spec in sys.argv[1:]:
    name, pinned = spec.split('==')
    assert version(name) == pinned
"""
    return subprocess.run([python, '-I', '-B', '-c', check, *requirements],
                          stderr=subprocess.DEVNULL).returncode == 0


def main():
    if sys.version_info[:2] != (3, 12):
        raise SystemExit('本机识别需要 Python 3.12。')
    text = PINS.read_text(encoding='utf-8')
    requirements = [line.strip() for line in text.splitlines()
                    if line.strip() and not line.lstrip().startswith('#')]
    revision = hashlib.sha256(text.encode()).hexdigest()[:12]
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.cache').resolve()
    folder = base / 'KeyMind' / 'venvs' / ('py312-' + revision)
    if folder.resolve() != folder or folder.is_relative_to(HERE.parent):
        raise SystemExit('请使用项目外的独立用户缓存目录。')
    python = folder / 'Scripts' / 'python.exe'
    if not ready(python, requirements):
        print('首次准备本机识别需要联网下载 Python 依赖和约 74 MB 的模型。缓存完整后可离线运行。', flush=True)
        venv.EnvBuilder(with_pip=True).create(folder)
        subprocess.run([
            python, '-I', '-B', '-X', 'utf8', '-m', 'pip', '--isolated', '--disable-pip-version-check',
            '--require-virtualenv', '--no-input', '--no-cache-dir', 'install', '--only-binary=:all:', '-r', PINS,
        ], check=True, env={**os.environ, 'PIP_CONFIG_FILE': os.devnull})
        if not ready(python, requirements):
            raise SystemExit('无法加载指定版本的识别依赖，请检查 Python 3.12 和系统运行库。')
    # -E 和 -s 保留脚本目录内的模块，忽略外部 Python 路径和用户安装的包。
    return subprocess.call([python, '-E', '-s', '-B', '-X', 'utf8', HERE / 'start_local.py',
                            *sys.argv[1:]])


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print('已停止。')
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        sys.exit(f'准备本机识别失败，请检查网络和缓存目录权限。{exc}')
