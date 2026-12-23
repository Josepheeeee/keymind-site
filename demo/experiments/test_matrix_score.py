"""离线复核归档分母及计分器，不能用最终数量掩盖中间错误。"""
import unittest
from copy import deepcopy
from matrix_score import HERE, TASKS, judge, read, valid


class Archive(unittest.TestCase):
    def setUp(self):
        self.rows=read(HERE/'matrix-main.jsonl')

    def test_complete(self):
        def keys(rows):
            return {(r['mode'],r['name']) for r in rows}
        self.assertEqual(len(self.rows),28)
        self.assertEqual(keys(self.rows),{(m,n) for m in 'ABCD' for n in TASKS})
        inputs={x['name']:[p['text'] for p in x['parts']] for x in read(HERE/'matrix-input.jsonl')}
        for r in self.rows:
            self.assertTrue(valid(r))
            self.assertEqual([s['text'] for s in r['steps']],inputs[r['name']])
        bad=read(HERE/'matrix-invalid.jsonl')
        self.assertEqual(keys(bad),{(m,n) for m in 'BD' for n in ('price','ask')})
        self.assertFalse(any(map(valid,bad)))
        for name in ('mic','control','mic-control'):
            rows=read(HERE/f'matrix-{name}.jsonl')
            self.assertEqual(len(rows),4)
            self.assertEqual(keys(rows),{(m,'price') for m in 'ABCD'} if name=='mic' else
                             {(m,n) for m in 'AD' for n in ('price','drop')})
            for r in rows:
                self.assertEqual((r['advance'],r['mic']),('control' in name,'mic' in name))
                self.assertTrue(valid(r))

    def test_reject(self):
        for name,corrupt in [
            ('long',lambda r:r['steps'][0]['ids'].pop()),
            ('pick',lambda r:r['steps'][0].update(selected='K03')),
            ('pick',lambda r:r['history'].pop()),
            ('pick',lambda r:r['changes'].append(r['changes'][-1])),
            ('ask',lambda r:r['steps'][1].update(answer='已帮你更改')),
            ('no',lambda r:r['changes'].append(dict(count=1000,selected='K01',picks=['K01'])))]:
            r=deepcopy(next(x for x in self.rows if x['name']==name))
            self.assertTrue(judge(r)[1])
            corrupt(r)
            self.assertFalse(judge(r)[1])


if __name__=='__main__':
    unittest.main()
