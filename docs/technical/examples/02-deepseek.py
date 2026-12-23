"""KeyMind 固定样本探测。默认只验请求与响应契约，不联网、不读取密钥。"""
import argparse
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import sys
from time import perf_counter

EXPECTED = {"maxFen": 45000, "wireless": None}
CASES = {
    "flash": ("/chat/completions", "application/json"),
    "asr": ("/v1/tools/asr", "multipart/form-data; boundary=KeyMindVoiceSample"),
}


def request_body(kind):
    if kind == "flash":
        return json.dumps({
            "model": "deepseek-flash",
            "thinking": {"type": "disabled"},
            "max_tokens": 96,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "合并键盘条件。只输出 JSON 对象，maxFen 为整数分上限，wireless 为 true 或 null（不限）。未提到的字段保留。"},
                {"role": "user", "content": "原要求500元以内，必须无线。现在再少五十，刚说的连接方式就别卡死了。"},
            ],
        }, ensure_ascii=False).encode("utf-8")
    # 限定为在实验环境核对过的合成音频，避免误发同名的真实录音。
    sample = Path("Huihui0.wav").read_bytes()
    if hashlib.sha256(sample).hexdigest() != "0a09c154cc64000c1c5d6fe37e36c415bc7dee400a0a98475a908a18b6ed1eb2":
        raise ValueError("合成样本不匹配")
    return (b'--KeyMindVoiceSample\r\nContent-Disposition: form-data; name="file"; filename="demo.wav"\r\n'
            b'Content-Type: audio/wav\r\n\r\n' + sample + b'\r\n--KeyMindVoiceSample--\r\n')


def score(kind, data):
    if kind == "asr":
        text = data["text"]
        return {"duration_ms": data["duration_ms"], "exact": {
            term: term in text for term in ("五百元以内", "必须无线", "四百五十元以内", "取消无线要求")
        }}
    choice = data["choices"][0]
    actual = json.loads(choice["message"]["content"])
    usage = data["usage"]
    return {
        "match": actual == EXPECTED and type(actual["maxFen"]) is int and choice["finish_reason"] == "stop",
        "model": data["model"],
        **{key: usage.get(key) for key in ("prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")}
    }


def probe(kind):
    body = request_body(kind)
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key and sys.stdin.isatty():
        key = getpass.getpass("输入本次测试的 DeepSeek 密钥（不回显） ")
    if not key or not key.strip():
        raise ValueError("缺少密钥")
    path, content_type = CASES[kind]
    connection = http.client.HTTPSConnection("api.deepseek.com", timeout=20)
    start = perf_counter()
    try:
        connection.request("POST", path, body, headers={
            "Content-Type": content_type, "Authorization": "Bearer " + key.strip()
        })
        response = connection.getresponse()
        if response.status != 200:
            raise SystemExit(f"DeepSeek HTTP {response.status}，未重试")
        data = json.loads(response.read(65536))
        result = score(kind, data)
        result["elapsed_ms"] = round(1000 * (perf_counter()-start), 1)
        print(json.dumps(result, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", choices=CASES, help="向官方服务发一次固定样本请求，可能收费")
    args = parser.parse_args()
    if not args.live:
        assert json.loads(request_body("flash"))["max_tokens"] == 96
        example = {"model": "offline", "usage": {}, "choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps(EXPECTED)}}]}
        assert score("flash", example)["match"]
        example["choices"][0]["finish_reason"] = "length"
        assert not score("flash", example)["match"]
        assert not score("asr", {"text": "必须无限", "duration_ms": 1000})["exact"]["必须无线"]
        print("离线请求与判分样例通过，未连接 DeepSeek。")
    else:
        try:
            probe(args.live)
        except (ValueError, KeyError, OSError, TypeError, IndexError, http.client.HTTPException) as exc:
            raise SystemExit(f"探测失败（{type(exc).__name__}），请核对样本、密钥、连接及响应格式。未自动重试。") from None
