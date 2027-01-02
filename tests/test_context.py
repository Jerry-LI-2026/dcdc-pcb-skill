import sys,unittest
from pathlib import Path
from importlib.util import find_spec
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
if find_spec('shapely'):
    from audit7 import audit,Limits,render


@unittest.skipUnless(find_spec('shapely'),'需要 Shapely 2')
class Context(unittest.TestCase):
    def layout(self,x=1,layer=12,signal='GPIO01',limit=.15,first='X'):
        pads=[['H',str(i),n,layer,u,v,1,1,0,'RECT']
              for i,(n,u,v) in enumerate([(first,0,0),('Y',2,0),('Z',0,2),('W',2,2)])]
        return audit(dict(unit='mm',pads=pads,lines=[['l',signal,2,x,-1,x,1,.2]]),
                     limits=Limits(pin_clearance=limit))

    def test_record_not_warning(self):
        r=self.layout()
        self.assertEqual(r['multi_pin']['checked'],4)
        self.assertEqual(r['multi_pin']['levels'],{'仅记录':1})
        self.assertEqual(r['rules'][2]['count'],0)

    def test_threshold(self):
        self.assertEqual(self.layout(.75)['rules'][2]['count'],0)
        self.assertEqual(self.layout(.74)['rules'][2]['count'],1)
        self.assertEqual(self.layout(.74,limit=.1)['rules'][2]['count'],0)
        self.assertEqual(self.layout(.59)['multi_pin']['levels'],{'接触或重叠':1})

    def test_net_and_layer(self):
        self.assertEqual(self.layout(.7,layer=1)['multi_pin']['unique_lines'],0)
        self.assertEqual(self.layout(.7,signal='X')['multi_pin']['unique_lines'],0)
        self.assertEqual(self.layout(.7,first='')['multi_pin']['levels'],{'网络待确认':1})
        unassigned=self.layout(.7,signal='')['rules'][2]
        self.assertEqual((unassigned['count'],unassigned['status']),(0,'待确认'))

    def test_networks(self):
        rows=[['x','GPIO09',1,0,0,9,0,.2],['y','B3',1,0,.4,9,.4,.2]]
        doc=dict(unit='mm',lines=rows)
        self.assertEqual(audit(doc)['net_roles']['B3']['role'],'unknown')
        r=audit(doc|dict(net_roles={'B3':'analog'}))
        self.assertIn('模拟',r['rules'][5]['items'][0]['context'])
        with self.assertRaises(ValueError):
            audit(doc|dict(net_roles={'missing':'digital'}))

    def test_power_and_escape(self):
        r=audit(dict(unit='mm',lines=[['x','VDD3.3',1,0,0,6,0,.2],['y','VDD5.0',1,0,.4,6,.4,.2]]))
        self.assertIn('电源耦合',r['rules'][5]['items'][0]['context'])
        self.assertNotIn('<script>',render(self.layout(signal='<script>')))

    def test_via_roles(self):
        for names,label in [(['GND']*3,'同地网'),(['AGND','GND','GND'],'不同地网'),
                            (['GPIO2','GND','GND'],'信号'),(['','GND','GND'],'未确认')]:
            r=audit(dict(unit='mm',vias=[[str(i),n,i*.7,0,.5] for i,n in enumerate(names)]))
            self.assertIn(label,r['rules'][0]['items'][0]['context'])
