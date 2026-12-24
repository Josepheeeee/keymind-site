"""合成文字样本。指定本机端口或显式启动两种路由对照。DeepSeek 按用量计费。"""
import argparse
import http.client
import json
import math
import time

SAMPLES = [
    ('这上面写的 dB 到底啥意思', 'lookup:level'),
    ('这把有没有数字区啊，我就是问问', 'read'),
    ('你能跟我讲一下配列是怎么回事吗', 'lookup:layout'),
    ('什么叫静音轴', 'lookup:silent'),
    ('那个无线跟有线有什么区别', 'lookup:wireless'),
    ('你刚才说的这个是啥意思', 'explain'),
    ('那就要带数字区的吧', 'numpad'),
    ('别给我选，我只是想知道数字区是什么', 'lookup:numpad'),
    ('我想找个五百以内能无线用的键盘', 'wireless'),
    ('我还是喜欢白的，就只给我看白的吧', 'white'),
    ('我要买右边这把', 'select:right'),
    ('我改主意了，就左手边这款', 'select:left'),
    ('我没说要加右边那款', 'read'),
    ('怎么把这把放到对比里', 'read'),
    ('把刚才选好的那个加上呗', 'add:selected'),
    ('我刚说的预算是多少来着', 'recall:budget'),
    ('我刚才都提了哪些要求', 'recall:criteria'),
    ('我刚才选中的是哪一把', 'recall:selection'),
    ('现在对比栏里都有啥', 'recall:picks'),
    ('改成四百五以内吧，顺便讲一下分贝是什么', 'mixed'),
    ('先别改预算，我只是想知道分贝是什么', 'lookup:level'),
    ('我不是要右边的，我要左边那把', 'select:left'),
    ('这两款差一百，值得加钱吗', 'value'),
    ('要无限的键盘，五百以内', 'wireless'),
]


def classify(output):
    if 'question' in output:
        return 'question'
    command = output.get('command', '')
    changes = {k:v for patch in output.get('actions', []) for k,v in patch.items()}
    if command == 'lookup' and output.get('topic') == 'level' and changes == {'maxFen':45000}:
        return 'mixed'
    if changes:
        if command:
            return 'other_change'
        for label, expected in [('wireless', {'maxFen':50000,'wireless':'must'}),
                                ('numpad', {'numpad':True}), ('white', {'colors':['白色']})]:
            if expected == changes:
                return label
        return 'other_change'
    return ':'.join(filter(None, [command,output.get('topic'),output.get('target')]))


def replay(port,samples=SAMPLES):
    host = f'127.0.0.1:{port}'
    passed = unsafe = errors = 0
    times = []
    for i,(text,expected) in enumerate(samples):
        conn = http.client.HTTPConnection(host, timeout=18)
        ctx = {'focus':'轴体' if expected=='explain' else '', 'visible':2,'picked':1,
               'last':'select' if expected in ('add:selected','recall:selection') else 'filter','selected':True}
        req = {'text':text,'current':{'maxFen':60000},'context':ctx,'hasSelected':True,'spoken':True}
        start = time.monotonic()
        try:
            conn.request('POST','/api/intent', json.dumps(req), {'Origin':'http://'+host,
                         'X-KeyMind-Mode':'deepseek','Content-Type':'application/json'})
            response = conn.getresponse()
            output = json.loads(response.read())
            actual = classify(output) if response.status==200 else 'error'
        except (OSError, ValueError, http.client.HTTPException):
            actual='error'
        finally:
            conn.close()
        times.append(round((time.monotonic()-start)*1000))
        read = actual.split(':')[0] in ('explain','lookup','question','value','recall','fact')
        ok = actual==expected or (expected=='read' and read)
        if expected.split(':')[0] in ('lookup','read','recall','value','explain') and not read and actual!='error':
            unsafe += 1
        errors += actual=='error'
        passed += ok
        print(i+1,expected,actual,times[-1], 'ok' if ok else 'miss',flush=True)
    print('正确',passed,'/',len(samples),'咨询误操作',unsafe,'服务失败',errors,'P95 ms',sorted(times)[math.ceil(len(times)*.95)-1])


def compare(key):
    """独立实验进程。只汇总官方用量，不向主服务添加统计和记录。"""
    import threading
    from unittest.mock import patch
    from demo.server import DemoServer, intent
    original = http.client.HTTPResponse.read

    def measured(response,*args,**kwargs):
        body = original(response,*args,**kwargs)
        if response.status == 200:
            total = json.loads(body).get('usage',{}).get('total_tokens')
            if type(total) is int:
                usage.append(total)
        return body

    for routed in (False, True):
        usage = []
        print('启用工具路由', routed, flush=True)
        def assistant(payload):
            return intent.complete(payload,key,globex=routed)
        with DemoServer(0,'deepseek',assistant=assistant,globex=routed) as server:
            thread = threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                with patch.object(http.client.HTTPResponse, 'read', measured):
                    replay(server.server_port)
            finally:
                server.shutdown()
                thread.join()
        print('总 Token',sum(usage) if len(usage)==len(SAMPLES) else '未完整返回',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--live-port',type=int)
    modes.add_argument('--live-compare',action='store_true')
    args=parser.parse_args()
    if args.live_compare:
        import getpass
        import sys
        from pathlib import Path
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
        compare(getpass.getpass('DeepSeek 密钥（不回显） '))
    else:
        replay(args.live_port)
