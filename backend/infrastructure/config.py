import os

from dotenv import dotenv_values

from .store import ROOT


def load_config(path=ROOT / ".env"):
    if path.is_file():
        for name, value in dotenv_values(
            path, encoding="utf-8-sig", interpolate=False
        ).items():
            if value is not None and (
                name.startswith("KEYMIND_") or name == "DASHSCOPE_API_KEY"
            ):
                os.environ.setdefault(name, value)
