# Python 与编程基础

[← 学习看板](README.md) · [商品样本](../public/catalog.js) · [网页筛选函数](../public/search.js)

**目标**　用最少的代码复现网站的筛选规则，并能解释每一步。

## 任务

- [ ] PY-01 **表示一款键盘**　用字典表示 K01，打印价格与配列。再用列表表示 K01、K04、K06，说明型号与编号的区别。
- [ ] PY-02 **独立写预算筛选**　先预测 500、499、300 三种输入。自己写函数，再运行下方示例核对，指出价格等于上限时的判断。
- [ ] PY-03 **组合多个条件**　增加无线和数字区参数，解释未勾选与明确要求的区别。用六条样本复现只剩 K02 的情况。
- [ ] PY-04 **处理非法输入**　为预算为空、负数、小数和字符串 500 编写断言。区分输入无效和没有结果。
- [ ] PY-05 **把练习变成可复用函数**　将样本存成 JSON，把读取、筛选和打印拆开。导入模块时不打印内容，换一组商品也能运行。

## 我的证据

在这里记录任务编号、自己的解释、练习文件或可复现的结果。卡住时也可以先写下具体问题。

## 参考资料

这是所有后端和 Agent 开发的基础。

| 知识点 | 需要掌握的程度 |
|---|---|
| 变量、字符串、数字 | 熟练使用 |
| List、Dict、Tuple、Set | 熟练使用 |
| if、for、while | 熟练使用 |
| 函数与参数 | 熟练使用 |
| 类与面向对象 | 能够独立编写 |
| JSON 文件读写 | 熟练使用 |
| 异常处理 | 理解 try/except |
| 类型注解 | 能看懂项目源码 |
| 装饰器 | 理解基本原理 |
| async / await | 重点掌握 |
| uv、pip、虚拟环境 | 能独立管理项目依赖 |
| Git、GitHub | 能提交代码、管理分支 |

**练习目标**　自己编写一个键盘筛选程序。

第一课先用字典表示一个具体规格，再用列表存放多个规格。把下面的代码保存为本地练习文件 search_demo.py，执行 `python search_demo.py`。此例只练习价格条件，完整网站还会处理无线、数字区和静音偏好。

```python
keyboards = [
    {"id": "K01", "name": "雾白 75", "price": 399, "layout": "75%"},
    {"id": "K04", "name": "松林 87", "price": 500, "layout": "TKL"},
    {"id": "K06", "name": "炭黑 98", "price": 599, "layout": "98%"},
]

def search_keyboard(budget: int) -> list[str]:
    return [item["id"] for item in keyboards if item["price"] <= budget]

assert search_keyboard(500) == ["K01", "K04"]
assert search_keyboard(499) == ["K01"]
assert search_keyboard(300) == []
print(search_keyboard(500))
```

**读源码**　`app/domain/catalog/product_search_spec.py`

**改到 KeyMind**　对照 [search.js](../public/search.js) 理解筛选条件。再给 Python 样本增加无线属性，用可选参数控制是否要求无线。

**独立验收**　能解释 499 和 500 的返回差异，能自己加一个无结果的测试。
