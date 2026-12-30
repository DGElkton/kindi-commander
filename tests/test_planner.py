from pathlib import Path
from unittest.mock import patch
import unittest

import commander as c


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.p=dict(mode='Automatic',name='demo',base=str(Path.home()),port='8110',route='8100',
                    models='9b,2b',use='0,1',pick='2',ctx='32768',threads='',memory='8g',
                    runtime='docker',lan=True,bridge=False,dflash=False)
        self.p.update({k:False for k in ('no-pair','no-dspine','no-dspark','no-dflash','no-mtp')})
        self.s=dict(name='kindi-demo',model='27b',engine='plan',port=8110,cards=['GPU-111','GPU-222'])
        self.base=patch.object(c,'group_base',return_value=('kindi-demo',Path('demo'),'8110','8100'))
        self.base.start()
        self.addCleanup(self.base.stop)

    def test_catalog_is_data(self):
        self.assertEqual(c.catalog_keys('MODELS = {\n "new-2.5": dict(),\n "../bad": dict(),\n}\n'),['new-2.5'])
        self.assertEqual(c.slug_for('new-2.5'),'new-2-5')

    def test_missing_image_model(self):
        with patch.object(c,'image_models',return_value=['new-2.5']):
            c.verify_catalog('new-2.5')
            with self.assertRaises(ValueError):c.verify_catalog('other')

    def test_automatic(self):
        args=c.plan_args(self.p)
        self.assertEqual(args[-7:],['--model','9b,2b','--use','0,1','--pick','2','--json'])
        self.assertNotIn('--pick',c.plan_args(self.p,False))

    def test_multiple(self):
        args=c.plan_args(dict(self.p,mode='Placement',spec='9b:0@8110 2b:1@8111'))
        self.assertIn('2b:1@8111',args)
        self.assertNotIn('--model',args)
        self.assertEqual(c.split_specs('27b:0,1'),['27b:0,1'])

    def test_invalid(self):
        for entry in ('9b:0 2b:0','--yes','27b:1,1','9b:1@0','2b:0;ls'):
            with self.assertRaises(ValueError):c.split_specs(entry)

    def test_check_plan(self):
        plan=dict(format=1,servers=[self.s])
        text,ids,ports=c.plan_summary(plan,'kindi-demo','8100')
        self.assertEqual(ports,{'8110'})
        self.assertEqual(ids,set(self.s['cards']))
        for change in [dict(name='kindi'),dict(cards=['GPU-111','GPU-111']),dict(port=8100)]:
            with self.assertRaises(ValueError):c.plan_summary(dict(format=1,servers=[dict(self.s,**change)]),'kindi-demo','8100')

    def test_installer(self):
        args=c.install_args(self.p,'data','plan.json')
        for flag in ('--plan','--lan','--no-bridge','--memory','--ctx'):self.assertIn(flag,args)
        self.assertNotIn('--api-key',args)
        self.assertNotIn('--yes',args)
        self.assertIn('4,9',c.install_args(dict(self.p,mode='Setup number',config='4,9'),'data'))
        with self.assertRaises(ValueError):c.install_args(dict(self.p,mode='Setup number',config='--purge'),'data')

    def test_preview_only(self):
        with patch.object(c,'download_installer'),patch.object(c.sp,'run') as run:
            c.advanced(dict(self.p,mode='Setup number',config='2',action='Preview'))
            self.assertEqual(run.call_count,1)
            self.assertIn('--dry-run',run.call_args.args[0])

    def test_manual_share(self):
        target=dict(id='a',gpu='GPU-111',policy='no',managed=True)
        other=dict(target,id='b',name='server',state='running',ok=True)
        inventory=[dict(id='GPU-111',total=12000,used=6000,free=5600)]
        self.assertEqual(c.share_check(target,[other],inventory,4900),5600)
        for mode,ok,need in [('always',True,500),('unless-stopped',True,2000),('no',False,2000),('no',True,5200)]:
            with self.assertRaises(ValueError):c.share_check(dict(target,policy=mode),[dict(other,ok=ok)],inventory,need)
        with self.assertRaises(ValueError):c.guard(target,[other],True)
