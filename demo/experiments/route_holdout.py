"""未用于首轮调试的口语改写。沿用 route_replay 的页面状态和判分规则。"""
import argparse

if __package__:
    from . import route_replay
else:
    import route_replay

CASES = [
    ('键盘写这个 dBA，我咋看它吵不吵', 'lookup:level'),
    ('能说说小键盘一般是拿来干嘛的吗', 'lookup:numpad'),
    ('我想搞明白百分之七十五配列讲的是啥', 'lookup:layout'),
    ('就是我点住的这项，能说得通俗点吗', 'explain'),
    ('我说的是右边那把好不好用，别给我选啊', 'read'),
    ('我还在考虑，先不要把它加进去', 'read'),
    ('要是我选右手那款会怎么样', 'read'),
    ('先等下，预算我说到哪了', 'recall:budget'),
    ('现在我一共限制了哪些条件来着', 'recall:criteria'),
    ('我已经放到对比栏的是哪把', 'recall:picks'),
    ('这个颜色我改主意了，只留白色', 'white'),
    ('那我希望有单独一块能输数字的地方', 'numpad'),
    ('五百封顶，别给我那种只能插线的', 'wireless'),
    ('就靠左那把好了，选它', 'select:left'),
    ('行，我就要最右手那一把', 'select:right'),
    ('刚才挑的放到对比栏里去吧', 'add:selected'),
]

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-port',type=int,required=True)
    route_replay.replay(parser.parse_args().live_port,CASES)
