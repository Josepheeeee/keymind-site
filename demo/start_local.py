"""准备中文 Zipformer 14M 并启动仅本机可访问的语音选购 Demo。"""
import argparse
import hashlib
import http.client
import os
import tarfile
import tempfile
import urllib.request
from pathlib import Path

MODEL = 'sherpa-onnx-streaming-zipformer-zh-14M-2023-02-23'
URL = f'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{MODEL}.tar.bz2'
# 与 docs/technical/02 的固定实验包一致。缓存命中时也逐个复核文件。
ARCHIVE = (74004050, '2cbd71b640d9c37d3784f29367333a4577b0398b62e9deeed418170b081cba8b')
FILES = {
    'tokens.txt': (48697, '8b294db9045d6e5f94647f4c1eec1af4da143a75053c399611444b378ff966ac'),
    'encoder-epoch-99-avg-1.int8.onnx': (21621684, '1c556ea57cec304e55ec4b72e52c1cc098bb01476ed7d90f3de939fe126487b1'),
    'decoder-epoch-99-avg-1.int8.onnx': (1888682, '22f123bb8cba9b38974b3df18a3f45e7081f4985ebb2e075d9f21f618c468bbf'),
    'joiner-epoch-99-avg-1.int8.onnx': (1795562, 'a7cf9d82757bdcf786059454495a9ca95e4bd7347f72473fc08d794475c36169'),
}


def cache_base():
    base = os.environ.get('LOCALAPPDATA') if os.name == 'nt' else os.environ.get('XDG_CACHE_HOME')
    return (Path(base) if base else Path.home() / '.cache') / 'KeyMind' / 'models'


def checked_copy(source, expected, target=None):
    size, checksum = expected
    digest = hashlib.sha256()
    total = 0
    while chunk := source.read(1024 * 1024):
        total += len(chunk)
        if total > size:
            raise ValueError('文件过大，已停止。')
        digest.update(chunk)
        if target is not None:
            target.write(chunk)
    if total != size or digest.hexdigest() != checksum:
        raise ValueError('模型文件大小或 SHA-256 不符，请使用指定版本的完整压缩包。')


def valid_cache(folder):
    for name, expected in FILES.items():
        file = folder / name
        if not file.is_file() or file.is_symlink() or file.stat().st_size != expected[0]:
            return False
        try:
            with file.open('rb') as stream:
                checked_copy(stream, expected)
        except ValueError:
            return False
    return True


def unpack(archive, staging):
    # 绝不使用归档路径拼装输出目录。忽略脚本、测试音频及其他权重。
    allowed = {f'{MODEL}/{name}': name for name in FILES}
    found = set()
    with tarfile.open(archive, 'r|bz2') as bundle:
        for member in bundle:
            name = allowed.get(member.name)
            if not name:
                continue
            if name in found or not member.isfile() or member.size != FILES[name][0]:
                raise ValueError('模型包中的文件类型、大小或数量不符。')
            with bundle.extractfile(member) as source, (staging / name).open('xb') as dest:
                checked_copy(source, FILES[name], dest)
            found.add(name)
    if found != set(FILES):
        raise ValueError('模型包缺少必要的文件。')


def prepare(base, archive=None):
    base = base.resolve()
    folder = base / MODEL
    if base.is_relative_to(Path(__file__).resolve().parents[1]) or folder.resolve() != folder:
        raise ValueError('请使用项目外的独立用户缓存目录。')
    if archive is None and valid_cache(folder):
        return folder
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='prepare-', dir=base) as temp:
        staging = Path(temp)
        package = staging / 'model.tar.bz2'
        if archive is None:
            print('首次使用或缓存需要修复，从 GitHub 下载中文识别模型（约 74 MB）…', flush=True)
            source = urllib.request.urlopen(URL, timeout=45)
        else:
            source = archive.open('rb')
        with source, package.open('xb') as target:
            checked_copy(source, ARCHIVE, target)
        if valid_cache(folder):
            return folder
        print('压缩包校验通过，正在准备四份识别文件…', flush=True)
        unpack(package, staging)
        # 所有文件通过核对后才安装，保留同目录中可能存在的其他文件。
        folder.mkdir(exist_ok=True)
        for name in FILES:
            (staging / name).replace(folder / name)
    if not valid_cache(folder):
        raise ValueError('缓存复核失败，未启动识别服务。')
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='使用本机已有的指定版本 .tar.bz2，免联网下载')
    parser.add_argument('--prepare-only', action='store_true', help='仅准备并核对模型，不启动服务')
    parser.add_argument('--port', type=int, default=8765, help='本机端口，默认 8765')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('端口须在 1 至 65535 之间。')
    try:
        folder = prepare(cache_base(), args.archive)
    except ValueError as exc:
        parser.error(str(exc))
    except (OSError, EOFError, tarfile.TarError, http.client.HTTPException):
        parser.error('无法准备模型，请检查下载连接、缓存目录权限及可用空间，或用 --archive 指定已有压缩包。')
    print(f'本机识别模型已核对  {folder}', flush=True)
    if args.prepare_only:
        return
    if __package__:
        from .server import DemoServer, Zipformer, Utterance
    else:
        from server import DemoServer, Zipformer, Utterance
    try:
        model = Zipformer(folder)
    except Exception:
        parser.error('无法加载本机模型。请在项目目录执行 python -m pip install -r demo/requirements.txt 后重试。')
    try:
        with DemoServer(args.port, 'local', lambda: Utterance(model=model)) as server:
            print(f'请在浏览器打开 http://127.0.0.1:{args.port}/  按 Ctrl+C 停止。', flush=True)
            server.serve_forever()
    except OSError:
        parser.error('无法监听本机端口，请尝试通过 --port 指定其他可用端口。')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('已停止。')
