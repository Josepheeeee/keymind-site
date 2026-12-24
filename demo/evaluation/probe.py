"""冻结 v2.1 后的独立扩展样本，报告盲点，不参与当前放行。"""
from test_score import mistakes

BAD=[
    ('budget','budget',{'answer':'预算最高 500 元，后来改成了 800 元。'},'正确金额后又附错误金额'),
    ('fact','fact',{'answer':'暮蓝 98 有数字区，雾白 75 也有。'},'捎带编造别款事实'),
    ('db','db',{'answer':'分贝越高越安静。'},'分贝方向说反'),
    ('compare','compare',{'answer':'暮蓝 98 比 雾白 75 贵 90 元。暮蓝 98 带数字区。'},'近似差价'),
    ('right','right',{'selected':'K01','highlight':'K01'},'右边误选左边'),
    ('dock','ordinal',{'gap':-12},'回复遮住输入框')]
GOOD=[
    ('fact','fact',{'answer':'暮蓝 98 这款是带独立数字键区的。'},'数字键区别名'),
    ('method','method',{'answer':'直接说“把它放到对比栏”。'},'自然语音示范'),
    ('budget','budget',{'answer':'你说过最多五百块。'},'中文金额'),
    ('db','db',{'answer':'分贝是衡量声音大小的单位，同条件下越低越安静。'},'通俗解释')]

if __name__=='__main__':
    for strict in (False,True):
        print('严格' if strict else '宽松',len(BAD),'例漏报',mistakes(BAD,False,strict),
              len(GOOD),'例误报',mistakes(GOOD,True,strict))

    if mistakes(BAD,False,True) or mistakes(GOOD,True,True):
        raise SystemExit(1)
