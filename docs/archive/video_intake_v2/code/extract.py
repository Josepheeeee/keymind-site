"""片名和全文独立交叉验证。所有区间均用原视频秒数、左闭右开。"""
import re
from collections import defaultdict
from functools import lru_cache

from .source import GROUP, SOUND, SOUND_TITLE, aliases

MULTI = re.compile(GROUP.pattern + r"|全家桶|混剪|不同型号|多[把种组款]|[两三四五六七八九十\d]+(?:种(?!颜色|灯效|连接)|把|款)|\bvs\.?\b|PK赛|[&与和/+]\s*[a-z]{1,8}\d{2,}", re.I)
CUT = re.compile(r"下一[款把组]|下一个(?!键|按键)|(?<!转)换[成上到](?!(?:蓝牙|有线|无线|2\.4g|连接)(?:模式|连接|通道|$|[，。]))|第[一二三四五六七八九十\d]+款|对比|相比|另[一外][款把]|还有一款|竞品|前一款|其他型号", re.I)
REFERENCE = re.compile(r"原版.+价格相同|(?:和|跟).{1,18}(?:相同|一样|相比)|(?:相比|对比|不如|比起|而非|不是)"
                       r"|的视频已经过去|(?:上期|之前|以前)(?:我|我们|是)?(?:做过|介绍过|测过|评测过|开箱过)")
ANCHOR = re.compile(r"开箱|介绍|测评|评测|主角|这[款把个]|接下来|现在|带来|展示|第.{1,3}款|下一款|换成|换到|听听|听一下|试听|打字[音声]|试打")
NEGATIVE = re.compile(r"不是|没有|不支持|不带|没带|未配备|不配备|并非|如果|可能|可选|应该是|[?？]")
REMOVED = re.compile(r"(?:无|未配备|没[放加装带]|不[放加装含带用]|取消|拿掉|去掉|移除|拆掉|缺少)(?:了|任何|一层|这层|这个|原装)?$")
OTHER_VERSION = re.compile(r"(?:后续|以后|后[边面]|将来|未来|下代).{0,12}(?:会|推出|新增)|"
                           r"会有一款|将会|即将|计划推出|另[一外](?:个|款|种)?版本|其他版本|建议[买用选换]")
NON_KEY = re.compile(r"旋钮.*声音|试麦|背景音乐|纯音乐|音乐欣赏|拍手|敲桌|笑话")
HANDLING = re.compile(r"拆开|拆下|取出|取下|撬开|卸下|装上|装回|拧紧|拆包|开包装|拔轴|拔键帽|螺丝|撕膜|撕开|敲外壳|敲底壳|打开看看|看看有啥配件")
SIDE_BY_SIDE = re.compile(r"左右[手边]|[左右]边|[左右]手[是的]")
EXAMPLE = re.compile(r"举例|例如|比如|为例|有点像|类似于|参照|上一?代|升级款|的基础上|相对于")
HANDOFF = re.compile(r"下面这个是|接下来(?:是|看|介绍)|现在(?:是|看|介绍)|下一个|下一[款把组]|"
                     r"另[一外][款把]|第[一二三四五六七八九十\d]+款|换[成上到]|实测|上手试")
RETURN = re.compile(r"回到(?:今天|这次|本期|我们|咱们)的?主角")
CONFIG_COUNT = re.compile(r"[两二三四五六七八九十\d]+[款种]\s*(?:颜色|配色|灯效|连接方式|(?:连接)?模式)")


def norm(s):
    return re.sub(r"[\s_-]", "", s.casefold())


class Index:
    def __init__(self, products):
        self.kind = {pid: p[2] for pid, p in products.items()}
        self.keys = defaultdict(set)
        self.brands = {}
        variants = set()
        for pid, (brand, model, _) in products.items():
            self.brands[pid] = [norm(x) for x in aliases(brand)]
            for alias in aliases(model):
                key = norm(alias)
                if key.isdigit() or len(key) < 2 or (len(key) == 2 and not key.endswith("轴")):
                    continue
                if re.fullmatch(r"v\d+|pro|max|plus|ultra|gaming|黑色|白色|系列|标准版", key):
                    continue
                self.keys[key].add(pid)
                expr = re.escape(alias.casefold()).replace(r"\ ", r"[\s-]*")
                # 只在英文数字一侧要求词边界，允许英文品牌紧邻中文型号。
                if key[0].isascii():
                    expr = r"(?<![a-z0-9])" + expr
                if key[-1].isascii():
                    expr += r"(?![a-z0-9])"
                variants.add(expr)
        self.pattern = re.compile("(?:" + "|".join(sorted(variants, key=len, reverse=True)) +
                                  r")(?![\s_-]*(?:pro|max|plus|ultra|gaming|v\d|[二三四]代))")

    @lru_cache(maxsize=16384)
    def matches(self, text):
        text = re.sub(r"(?<=[a-z])[\s-]+(?=\d)", "", text.casefold())
        found = set()
        for match in self.pattern.finditer(text):
            key = norm(match[0])
            choices = self.keys[key]
            branded = {i for i in choices if any(b in norm(text) for b in self.brands[i])}
            if branded:
                found.update(branded)
            elif len(key) >= 3 and not (key.isascii() and key.isalpha()):
                found.update(choices)
        return frozenset(found)

    def ids(self, text, kind=None):
        return {i for i in self.matches(text) if kind is None or self.kind[i] == kind}


TAGS = {
    "结构": r"gasket(?:弹力臂)?(?:结构)?|船壳|top结构|弹片结构",
    "定位板": r"(?:PC|FR4|POM|PP|铝合金|碳纤维|黄铜|钢|玻纤)的?定位板",
    "填充": r"(?:poron|硅胶填充|消音棉|夹心棉|轴下垫|底棉|轴座棉|[一二三四五六七八九\d]层填充)",
    "轴体": r"(?:搭载|采用|使用|配备|选配|轴体是)(?:的是|了|的)?(?:\w{1,8}(?:出品的|自研的))?(?!一[个颗]|五[角脚]|三[角脚])(\w{1,8}(?<!卫星)轴(?:pro|v\d)?)(?!体|座)",
    "键帽": r"(?:PBT|ABS|热升华|二色|双色|侧刻|正刻)(?:二色|双色|热升华)?键帽",
    "连接方式": r"三模|双模|蓝牙|2\.4G|有线连接",
    "背板材质": r"(不锈钢|钢化玻璃|铝合金|碳纤维|黄铜)背板",
    "旋钮": r"(?:配备|搭载|带有|带|多了|装有|采用)(?:了)?(?:一[个颗枚])?(?:[\u4e00-\u9fff]{1,4}的)?(旋钮)",
    "屏幕": r"(?:配备|搭载|自带|带有|带|内置|装有|它的|键盘上的)(?:了)?(?:一[块个])?(?:小|彩色|液晶|OLED|LCD)?(屏幕)",
    "触发力": r"(?:触发|导通)(?:压)?力?[:：为是]?[\d.]+(?:gf|g|克)",
    "初始压力": r"初始压力[:：为是]?[\d.]+(?:gf|g|克)",
    "触底压力": r"触底压力[:：为是]?[\d.]+(?:gf|g|克)",
    "弹簧": r"[\d.]+(?:mm|毫米)的?(?:[单双二三]段)?弹簧",
    "轴心材质": r"轴心(?:是|采用)(POM|PC|尼龙|UPE)材质",
    "手感": r"(?:它是|属于|这是)(?:一[款个])?(?:[轻中重]压力的?)?(提前段落轴|线性轴|段落轴)",
    "行程": r"(?:总行程|预行程|触发行程)(?:的话)?[:：为是]?[\d.]+(?:mm|毫米)",
}


def parameters(index, pid, page, rows, mode):
    seen = set()
    for a, _, sentence in rows:
        if NEGATIVE.search(sentence) or REFERENCE.search(sentence) or OTHER_VERSION.search(sentence):
            continue
        values = []
        # 配色必须在标题和直接点名型号的原句中同时出现，不能从图像猜测。
        color = re.search(r"的([\u4e00-\u9fff]{1,4}[红橙黄绿青蓝紫灰白黑粉银])的?(?:开箱|配色|版本)", sentence)
        if not color and index.ids(page["title"],index.kind[pid]) == {pid}:
            color = re.search(r"^颜色(?:叫|是)([\u4e00-\u9fff]{1,4}[红橙黄绿青蓝紫灰白黑粉银])$", sentence)
        if (color and color[1] in page["title"] and (sentence.startswith("颜色") or
                index.ids(sentence, index.kind[pid]) == {pid})):
            values.append(("配色", color[1]))
        if index.kind[pid] == "轴体":
            base = re.search(r"(有封底|无封底|封底设计)的([\w]{1,10}轴)", sentence)
            if base and index.ids(base[2], "轴体") == {pid}:
                values.append(("底壳结构", base[1]))
            bottom = re.search(r"(提前触底|长轴心触底|轴心柱触底|导轨触底)的?(?:结构|设计|方案)", sentence)
            if bottom:
                values.append(("触底方式", bottom[1]))
            material = re.search(r"(POM|PC|尼龙|UPE)(?:材质)?的?轴心", sentence, re.I)
            if material:
                values.append(("轴心材质", material[1]))
        for field, rule in TAGS.items():
            if index.kind[pid] == "轴体" and field in ("轴体","键帽","旋钮","屏幕","背板材质","连接方式","填充","定位板","结构"):
                continue
            text = sentence.replace(" ", "")
            match = re.search(rule, text, re.I)
            if match and not REMOVED.search(text[:match.start()]):
                values.append((field, match[1] if match.lastindex else match[0]))
        for field, value in values:
            if field == "轴体" and re.search("五角轴|三角轴|五脚轴|三脚轴|卫星轴",value):
                continue
            if (field, value.casefold()) not in seen:
                seen.add((field, value.casefold()))
                yield dict(参数=field, 值=value, BV=page["bvid"], 分P=page.get("number", 1),
                           秒=a, 原句=sentence, 来源=mode, 原表ID=pid)


def continuous(index, pid, cards):
    """孤立帧或中间缺一帧均不能延长归属。"""
    runs = []
    for (a, left), (b, right) in zip(cards, cards[1:]):
        if 0 < b-a <= 1 and index.ids(left, index.kind[pid]) == index.ids(right, index.kind[pid]) == {pid}:
            if runs and runs[-1][1] == a:
                runs[-1] = runs[-1][0], b
            else:
                runs.append((a, b))
    return runs


def parallel_topics(scoped, pid, mentions):
    """比较独立点名的讲解句，单句举例不等于分段讲解另一款。"""
    rivals = [s for _, s, ids in scoped if ids - {pid}]
    if not rivals:
        return False
    if any(SOUND.search(s) or HANDOFF.search(s) or SIDE_BY_SIDE.search(s) for s in rivals):
        return True
    # 只在目标点名明显占优时容纳无转场的少数竞品提及。
    direct = sum(not (REFERENCE.search(s) or EXAMPLE.search(s)) for s in rivals)
    return not mentions or len(mentions) < 2 * direct or (len(rivals) > 2 and len(rivals) > len(mentions))


def classify(index, pid, page, rows, mode, cards=()):
    """返回归属类别和依据。单独的关键词命中不能越过标题冲突。"""
    title = page["title"]
    kind = index.kind[pid]
    named = index.ids(title, kind)
    if not title.strip() or (named and pid not in named):
        return None, None
    if mode == "typing":
        if (not rows and index.ids(title) == {pid} and not MULTI.search(title)
                and (not re.search("拆解|开箱|拆包|组装|包装|改造", title)
                     or re.search("打字[音声]|按键声|敲击|typing", title, re.I))
                and not CUT.search(title) and not NON_KEY.search(title) and SOUND_TITLE.search(title)):
            return "typing", title
        return None, None
    if not rows:
        return None, None
    scoped = [(a, s, index.ids(s, kind)) for a, _, s in rows]
    mentions = [(a, s) for a, s, ids in scoped if ids == {pid} and not REFERENCE.search(s)
                and not EXAMPLE.search(s) and not re.search(r"如果|假如|而不是|误以为|并非|不像", s)]
    # “对比上一代”不能单独决定整片归类，但显式合集、分段或多款试听仍按合集。
    multi_intro = any(a <= 30 and MULTI.search(CONFIG_COUNT.sub("", s)) and
                      (not (REFERENCE.search(s) or EXAMPLE.search(s)) or SOUND.search(s)
                       or re.search(r"合集|全系|横评|盘点|多款|分别|混剪|全家桶", s))
                      for a, s, _ in scoped)
    group = bool(MULTI.search(title) or multi_intro or len(named) > 1
                 or parallel_topics(scoped, pid, mentions))
    if group:
        if (pid in named or MULTI.search(title)) and (mentions or continuous(index, pid, cards)):
            return "group", title
        return None, None
    if named != {pid}:
        return None, None
    for a, s in mentions:
        if a < 60 or ANCHOR.search(s) or len(mentions) > 1:
            return "single", s
    if any(a < 30 for a, b in continuous(index, pid, cards)):
        return "single", "标题与片头连续画面型号一致"
    return None, None


def handling(rows, a, b):
    before = next((s for _, end, s in reversed(rows) if end <= a), "")
    after = next((s for start, _, s in rows if start >= b), "")
    return bool(NON_KEY.search(before) or NON_KEY.search(after) or
                HANDLING.search(before) or HANDLING.search(after))


def gaps(duration, blocked, minimum=3):
    cursor = 0.
    for a, b in sorted(tuple(x) for x in blocked) + [(duration, duration)]:
        if min(a, duration) - cursor >= minimum:
            yield cursor, min(a, duration)
        cursor = max(cursor, b)


def evidence(index, pid, page, rows, mode, cards=(), duration=None, spans=()):
    """先界定讲解对象，再取交集。绝不把一个合集中无人声的全段默认分给某一款。"""
    cards = sorted(cards)
    role, proof = classify(index, pid, page, rows, mode, cards)
    if not role:
        return [], []
    stop = duration if duration is not None else 3600
    if role == "typing":
        return ([], []) if spans else ([(0, stop)], [])
    single = role == "single"
    named = {pid}
    kind = index.kind[pid]
    start = next((a for a,_,s in rows if s == proof), 0.) if single else 0.
    active = start if single else None
    allowed, cues, owned, cuts = [], [], [], []
    aside = False
    for a, b, s in rows:
        if a < start:
            continue
        ids = index.ids(s, kind)
        rival = bool(ids - named)
        # 竞品句无论是否含“对比”都终止原区间，不能先 continue 而留下未封口的试听窗。
        other_switch = kind == "轴体" and not ids and re.search(r"(?:这[个款]是|[左右]边的是).{1,12}轴", s)
        boundary = bool(CUT.search(s) or rival or other_switch or
                        (SIDE_BY_SIDE.search(s) and ids) or (MULTI.search(s) and SOUND.search(s)))
        if (single and not ids and "如果" in s and not SOUND.search(s)
                and re.search("键帽|消音棉|定位板|配色",s) and not re.search("另|一款|下一|其他型号",s)):
            boundary = False
        if boundary:
            aside = single and active is not None and not ids and "相比" in s and not SOUND.search(s)
            cuts.append((a, b))
            if active is not None and active < a:
                allowed.append((active, a))
            # 旧款价格仅作从句的比较基准，保留主语，但不认领比较句或延续此前试听提示。
            price = single and active is not None and active < a and re.search("原版.+价格相同", s)
            active = b if price and not CUT.search(s) and not SOUND.search(s) else None
        if REFERENCE.search(s) or (boundary and ids != named):
            continue
        # 同一行直接点名的参数可提取，音轨还需要明确段首或连续标签。
        anchor = ids == named and not SIDE_BY_SIDE.search(s) and not EXAMPLE.search(s) and not NEGATIVE.search(s) and (
            single or ANCHOR.search(s) or SOUND.search(s) or norm(s) in index.keys)
        if single and not ids and not boundary and RETURN.search(s):
            anchor = True
        if aside and not boundary and not ids and ("这把键盘" if kind == "键盘" else "这颗轴") in s:
            active, aside = b, False
        if anchor and active is None:
            active = b
        if ids == named or (active is not None and active <= a and (single or a-active <= 30)):
            owned.append((a, b, s))
        if active is not None and SOUND.search(s) and not NON_KEY.search(s):
            cues.append((b, b+25))
    if active is not None:
        allowed.append((active, stop))
    blocked = list(spans) + [(a, b) for a, b, _ in rows]
    if single and duration is not None:
        # 不把未开始讲解的片头音效、拆装等操作间隙认作试听。
        cues.extend((a,b) for a,b in gaps(stop, blocked) if a >= rows[0][1] and not handling(rows,a,b))
    windows = []
    for lo, hi in allowed:
        if not single:
            hi = min(hi, lo + 30)
        for a, b in cues:
            if lo <= a and min(hi, b) > a:
                windows.append((max(lo, a), min(hi, b)))
    if not single:
        # OCR 段也必须在切换处截断，不能绕过字幕边界。
        for a, b in continuous(index, pid, cards):
            for x, y in cuts:
                if a < y and b > x:
                    b = min(b, x)
            if b > a:
                windows.append((a, b))
    return windows, list(parameters(index, pid, page, owned, mode))

