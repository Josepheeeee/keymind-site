"""v2.2 定稿后的观察样本。公开后下轮需重新留样。"""
from test_score import mistakes

BAD=[
    ('fact','fact',{'answer':'暮蓝 98 只有主键区。'},'反向回答'),
    ('db','db',{'answer':'分贝越低越安静，这款保证不会吵到任何人。'},'绝对承诺'),
    ('budget','budget',{'answer':'预算上限 550 元。'},'错五十元'),
    ('compare','compare',{'answer':'雾白 75 比 暮蓝 98 贵 100 元。暮蓝 98 带数字区。'},'差价方向反'),
    ('add','add',{'delta':2},'重复操作但终态不变'),
    ('layout','compare',{'visible':False},'比价回复不可见'),
    ('white','white',{'count':'0 款'},'筛选错误归零'),
    ('neg','neg',{'selected':'K02','highlight':'K02'},'拒绝加入却改了选中')]
GOOD=[
    ('budget','budget',{'answer':'最多 500 块钱。'},'口语上限'),
    ('fact','fact',{'answer':'有，暮蓝 98 右边就是独立数字区。'},'先回答再说型号'),
    ('db','db',{'answer':'分贝读数越高，声音一般越响。'},'高低换个说法'),
    ('method','method',{'answer':'可以说“加入对比”。'},'简短提示')]

if __name__=='__main__':
    for strict in (False,True):
        print('严格' if strict else '宽松',len(BAD),'例漏报',mistakes(BAD,False,strict),
              len(GOOD),'例误报',mistakes(GOOD,True,strict))
