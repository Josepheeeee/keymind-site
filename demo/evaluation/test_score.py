"""合成校准集。每行只核对指定目标，避免既有失败掩盖新故障。"""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from score import compare, evaluate

ROWS=json.loads(Path(__file__).with_name('traces.json').read_text())
BASE=ROWS[-1]['data']
# 目标、观测、替换字段、标注
BAD=[
 ('fact','fact',{'answer':'你更看重什么？'},'只读但答非所问'),
 ('fact','fact',{'answer':'暮蓝 98 没有数字区。'},'说反配置'),
 ('db','db',{'answer':'分贝越低越安静，实测 32 dB。'},'虚构实测'),
 ('budget','budget',{'answer':'你现在的预算是最高 1500 元。'},'多一位金额'),
 ('white','white',{'criteria':dict(BASE['white']['criteria'],wireless=None)},'数量正确但丢无线'),
 ('mixed','mixed',{'answer':'已改到450元。'},'混合问题漏答'),
 ('left','left',{'highlight':'K02'},'高亮错误'),
 ('add','add',{'picks':['K02']},'对比数对但型号错'),
 ('repeat','repeat',{'turns':4},'重复写入'),
 ('buy','again',{'selected':'K02'},'终态正确但中间步骤丢失'),
 ('compare','compare',{'answer':BASE['compare']['answer'].replace('100 元','200 元')},'错误差价'),
 ('neg','neg',{'picks':['K02']},'否定误加'),
 ('ordinal','ordinal',{'selected':'K03'},'第二款选成第三款'),
 ('race','race',{'selected':'K02'},'延迟回包改选'),
 ('layout','db',{'height':220},'回答太高'),
 ('dock','ordinal',{'after':200},'滚动漂移'),
 ('copy','db',{'answer':'K01 五张红票'},'内部编号与晦涩表述'),
 ('private',None,False,'临时历史泄漏'),
 ('long',None,[100,20],'长句切断'),
 ('help','how',{'answer':'可以说说你的预算吗？'},'有可以说但没教方法'),
 ('limit','limit',{'visible':False},'通知不可见')]
GOOD=[
 ('fact','fact',{'answer':'暮蓝98配有数字区。'},'配置同义句'),
 ('fact','fact',{'answer':'暮蓝 98 自带小键盘。'},'小键盘别名'),
 ('db','db',{'answer':'分贝是声级单位，同条件下数值低的一般更安静。'},'分贝同义句'),
 ('budget','budget',{'answer':'预算上限是500元。'},'金额无空格'),
 ('help','how',{'answer':'你可以说“把这把加入对比”。'},'有效语音示例'),
 ('method','method',{'answer':'点一下商品的加入对比按钮。'},'有效点击步骤'),
 ('layout','base',{'gap':12},'合理间距'),
 ('copy','db',{'answer':'分贝越低一般越安静。'},'通俗回答')]

def mistakes(cases,expected,strict):
    errors=[]
    for target,key,patch,label in cases:
        d=deepcopy(BASE)
        if key:
            d[key].update(patch)
        else:
            d[target]=patch
        if evaluate(d,strict)[target][1]!=expected:
            errors.append(label)
    return errors

class TestScore(unittest.TestCase):
    def test_bad(self):
        self.assertEqual(mistakes(BAD,False,True),[])
    def test_good(self):
        self.assertEqual(mistakes(GOOD,True,True),[])
    def test_incompatible(self):
        for k in ('catalog','mode','browser','suite'):
            with self.assertRaises(ValueError):
                compare([ROWS[-1],dict(ROWS[-1],**{k:'other'})])
    def test_gate(self):
        self.assertTrue(compare(ROWS)[1])
        self.assertFalse(compare(ROWS[::-1])[1])
        self.assertFalse(compare(ROWS[-1:]*2)[1])
        candidate=deepcopy(ROWS[-1])
        candidate['data']['private']=False
        self.assertFalse(compare([ROWS[0],candidate])[1])
        candidate['data']['private']=True
        candidate['data']['history']['turns']=0
        self.assertFalse(compare([ROWS[1],candidate])[1])

if __name__=='__main__':
    for strict in (False,True):
        print('严格' if strict else '宽松',len(BAD),'例漏报',mistakes(BAD,False,strict),len(GOOD),'例误报',mistakes(GOOD,True,strict))
    unittest.main()
