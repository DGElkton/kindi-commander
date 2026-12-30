from commander import *
def sample():
    gs=[dict(index=str(i),id='GPU-demo'+str(i),name=n,used=u,total=t,load=l,temp=c)
        for i,(n,u,t,l,c) in enumerate([('GeForce GTX 1660 SUPER',3950,6144,64,59),('Quadro K1200',1850,4096,24,48)])]
    ps=[]
    for j,(i,m) in enumerate([(0,'bonsai-9b'),(1,'bonsai-2b'),(0,'bonsai-4b')]):
        ps.append(dict(id=m,name='kindi-'+m,model=m,ctx='24576',port=str(8093+j),bind='127.0.0.1',
                       path='~/Kindi/'+m,gpu=gs[i]['id'],managed=True,image=IMAGE,state='running' if j<2 else 'exited',ok=j<2))
    return gs,ps


import commander as c
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory

class Tests(unittest.TestCase):
    def setUp(self):
        self.gs,self.ps=sample()
        self.plan_mock=patch.object(c,'backup_plan',return_value=None)
        self.mock_plan=self.plan_mock.start()
        self.addCleanup(self.plan_mock.stop)
        for method,result in [('create_backup','snapshot'),('rotate',None)]:
            mock=patch.object(c,method,return_value=result)
            setattr(self,'mock_'+method,mock.start())
            self.addCleanup(mock.stop)
        self.p=dict(slug='new',model=MODELS[0],base='/tmp',gpu='GPU-demo0',bind='127.0.0.1',port='8096',ctx='24576')
    def test_instance_name_guidance(self):
        spec=dict(self.p,slug='Hindsight-9B')
        path=check(spec,self.gs,self.ps,False)
        self.assertEqual(path.name,'Hindsight-9B')
        args=command(spec,path,'1000:1000')
        name='kindi-Hindsight-9B'
        self.assertEqual(args[args.index('--name')+1],name)
        self.assertEqual(bridge_home(name).name,name)
        self.assertTrue(deletable(dict(self.ps[0],name=name)))
        self.assertEqual(slug_for('New-2.5B'),'New-2-5B')
        with self.assertRaisesRegex(ValueError,'already assigned'):
            check(spec,self.gs,[dict(self.ps[0],name=name)],False)
        for invalid in ('Bad Name','_name','a'*41,''):
            with self.assertRaises(ValueError) as caught:
                check_instance_name(invalid)
            self.assertIn('A-Z, a-z',str(caught.exception))
        for valid in ('hindsight-9b','1_model','a'*40):
            check_instance_name(valid)

    def test_validation(self):
        check(self.p,self.gs,self.ps,False)
        for k,v in [('port','8094'),('slug','../outside'),('slug','bonsai-2b'),('gpu','fake'),('ctx','0'),('model','oops'),('bind','other')]:
            with self.assertRaises(ValueError):check(dict(self.p,**{k:v}),self.gs,self.ps,False)
    def test_gpu(self):
        self.assertEqual(conflict(self.p,self.ps),['kindi-bonsai-9b'])
        cmd=command(self.p,'/tmp/a b','1000:1000')
        for arg in ['device=GPU-demo0','127.0.0.1:8096:8093','type=bind,src=/tmp/a b,dst=/data','KINDI_MODEL=bonsai-2b','KINDI_CTX=24576']:
            self.assertIn(arg,cmd)
        self.assertNotIn('KINDI_API_KEY',cmd)
        self.assertIn('KINDI_API_KEY',command(dict(self.p,bind='0.0.0.0'),'/tmp','1:1'))
    def test_existing(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):check(dict(self.p,base=str(Path(tmp).parent),slug=Path(tmp).name),self.gs,self.ps)
    def test_upgrade(self):
        for state,healthy in [('running',True),('running',False),('exited',False)]:
            with TemporaryDirectory() as tmp:
                obj=dict(Name='/kindi-NeW',Id='a'*64,Image='old',Config=dict(Image=IMAGE,Labels={LABEL:'GPU-demo0'},User='1000:1000',Env=['KINDI_MODEL=bonsai-2b','KINDI_CTX=24576']),State=dict(Status=state),HostConfig=dict(PortBindings={'8093/tcp':[dict(HostIp='127.0.0.1',HostPort='8096')]}),Mounts=[dict(Source=tmp,Destination='/data')])
                calls=[]
                def fake(*a,**kw):
                    calls.append(a)
                    if a[1:3]==('inspect','--type'):return json.dumps([dict(obj,Id='newid',Image='false') if a[-1]=='newid' else obj])
                    if a[1]=='create':return 'newid'
                    return 'false'
                with patch.object(c,'backup_info',return_value=(None,{'state':state})),patch.object(c,'local'),patch.object(c,'run',fake),patch.object(sp,'run'),patch('builtins.input',return_value='UPDATE'),patch.object(c,'ready',return_value=healthy):
                    if state=='running' and not healthy:
                        with self.assertRaises(RuntimeError):upgrade(obj['Id'])
                        self.assertEqual(calls[-1],('docker','start',obj['Id']))
                    else:
                        upgrade(obj['Id'])
                        self.assertEqual(('docker','start','newid') in calls,state=='running')
                        self.assertLess(calls.index(('docker','update','--restart=no',obj['Id'])),next(i for i,x in enumerate(calls) if x[1]=='rename'))
    def test_index_assignment(self):
        gpu=dict(self.gs[0],selectable=True)
        self.assertTrue(assigned(gpu,dict(gpu='0')))
        self.assertTrue(assigned(gpu,dict(gpu=gpu['id'])))
        self.assertFalse(assigned(gpu,dict(gpu='1')))
        self.assertFalse(assigned(gpu,dict(gpu='all / unknown')))
        self.assertFalse(assigned(dict(gpu,selectable=False),dict(gpu='0')))
    def test_encoding(self):
        source=Path(c.__file__).read_text(encoding='utf8')
        self.assertNotIn(chr(0xe2)+chr(0x20ac),source)
        self.assertNotIn(chr(0xc2)+chr(0xb0),source)
    def test_redacted_copy(self):
        from unittest.mock import MagicMock
        with TemporaryDirectory() as tmp,patch.object(c,'LOGDIR',Path(tmp)):
            record('KINDI_API_KEY=hidden_key\nAuthorization: Bearer hidden_token\nGPU available\npassword: hidden_pw\nhttps://bob:hidden_url@host/\napi key: hidden_value\nprompt: hidden_prompt','maintenance.log')
            result=report([],[],None)
            self.assertNotIn('hidden_',result)
            self.assertIn('GPU available',result)
            self.assertNotIn('hidden_',Path(tmp,'maintenance.log').read_text())
            root=MagicMock()
            copy_text(root,result)
            root.clipboard_append.assert_called_once_with(result)
            self.assertEqual(Path(tmp,'maintenance.log').stat().st_mode&0o777,0o600)
    def test_terminal_failure(self):
        from io import BytesIO
        from unittest.mock import MagicMock
        out=MagicMock();out.buffer=BytesIO()
        with TemporaryDirectory() as tmp,patch.object(c,'LOGDIR',Path(tmp)),patch.object(c.sys,'stdout',out):
            code=capture([sys.executable,'-u','-c','import sys; print("step 3");print("failed step",file=sys.stderr);print("API_KEY=fakevalue");sys.exit(9)'])
            self.assertEqual(code,9)
            saved=history('maintenance.log',50)
            self.assertIn('step 3',saved);self.assertIn('failed step',saved)
            self.assertNotIn('fakevalue',saved)
            self.assertIn(b'failed step',out.buffer.getvalue())
    def test_maintenance_result(self):
        with TemporaryDirectory() as tmp,patch.object(c,'LOGDIR',Path(tmp)),patch.object(c,'capture',return_value=17):
            logged_operation('--upgrade','a'*64)
            self.assertIn('exit code 17',report([],[],None))
    def test_406(self):
        def fake(args,**kwargs):
            if args[0]=='bash':return sp.CompletedProcess(args,0)
            if 'amirhusain.com' in args[-1]:return sp.CompletedProcess(args,22,'406','Not Acceptable')
            self.assertEqual(args[-1],'https://raw.githubusercontent.com/ahtx/kindi/v1.0.0/install.sh')
            Path(args[args.index('--output')+1]).write_bytes(b'#!/bin/bash\n# Kindi --dry-run\n')
            return sp.CompletedProcess(args,0,'200','')
        with TemporaryDirectory() as folder,patch.object(sp,'run',side_effect=fake),patch.object(c,'latest_release',return_value='v1.0.0'):
            path=Path(folder)/'install.sh'
            download_installer(path)
            self.assertTrue(path.exists())
    def test_reject_html(self):
        with TemporaryDirectory() as folder,patch.object(sp,'run',return_value=sp.CompletedProcess([],0,'200','')):
            path=Path(folder)/'install.sh'
            path.write_text('<html>blocked</html>')
            with self.assertRaises(ValueError):fetch_script('https://example.org',path)
    def test_no_execution_on_failure(self):
        with patch.object(c,'original_profile',return_value=self.original_sample()[0]),patch.object(c,'fetch_script',side_effect=RuntimeError('406')),patch.object(c,'latest_release',return_value='v1.0.0'),patch.object(sp,'run') as launch:
            with self.assertRaises(RuntimeError):legacy(True)
            launch.assert_not_called()
    def original_sample(self):
        p=dict(id='a'*64,image='kindi:0.9.5',model='bonsai2-4b',size='4b',gpu='0',ctx='16384',port='8093',
            bind='0.0.0.0',path='/home/example/.kindi',key_ok=True)
        menu='    1) every GPU\n   4) Ternary-Bonsai-2 4B on GPU 0 (NVIDIA GeForce GTX 1660 SUPER)\n   8) Ternary-Bonsai-2 4B on GPU 1 (Quadro K1200)'
        plan='''    ok  server 1: Ternary-Bonsai-2 4B (bonsai2-4b) on GPU(s) 0, context 16384
    $ docker stop kindi
    $ docker rm -f kindi
    $ docker run -d --name kindi --restart unless-stopped -u 1000:1000 -v /home/example/.kindi:/data --gpus all -e CUDA_VISIBLE_DEVICES=0 -p 0.0.0.0:8093:8093 -e KINDI_PACK=/data/pack-4b -e KINDI_CTX=16384 -e KINDI_HEAD=exact -e KINDI_MODEL_NAME=bonsai2-4b -e KINDI_HOST=0.0.0.0 -e KINDI_API_KEY=fake kindi:1.0.0 serve'''
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)/'.kindi';root.mkdir()
        (root/'api-key').write_text('fake'+chr(10))
        (root/'api-key.env').write_text('KINDI_API_KEY=fake'+chr(10))
        plan=plan.replace(p['path'],str(root)).replace('-e KINDI_API_KEY=fake','--env-file '+str(root/'api-key.env'))
        p['path']=str(root)
        return p,menu,plan
    def test_env_file(self):
        p,menu,plan=self.original_sample()
        self.assertTrue(verify_plan(plan,p))
        self.assertTrue(verify_plan(plan.replace('--env-file ','--env-file='),p))
        for suffix in [' -e KINDI_API_KEY=other',' --env KINDI_API_KEY',' --env-file /tmp/other',' --env=KINDI_API_KEY=other']:
            self.assertFalse(verify_plan(plan+suffix,p))
        self.assertFalse(verify_plan(plan.replace('api-key.env','different.env'),p))
        target=Path(p['path'])/'api-key.env'
        for contents in ['','KINDI_API_KEY=other','KINDI_API_KEY=fake\nKINDI_API_KEY=fake','KINDI_API_KEY=fake\nKINDI_CTX=5']:
            target.write_text(contents)
            self.assertFalse(verify_plan(plan,p))
        target.unlink()
        self.assertFalse(verify_plan(plan,p))
    def test_confirm_rechecks_key(self):
        p,menu,plan=self.original_sample()
        def changed(prompt):
            (Path(p['path'])/'api-key.env').write_text('KINDI_API_KEY=changed')
            return 'UPGRADE'
        with patch.object(c,'original_profile',return_value=p),patch.object(c,'download_installer'),patch.object(c,'preview',side_effect=[menu,plan]),patch.object(sp,'run') as launch,patch('builtins.input',side_effect=changed):
            with self.assertRaises(ValueError):legacy(False)
            launch.assert_not_called()
    def test_preserved_and_rotated(self):
        p,menu,plan=self.original_sample()
        with patch.object(c,'original_profile',return_value=p),patch.object(c,'download_installer'),patch.object(c,'preview',side_effect=[menu,plan]),patch.object(sp,'run') as launch,patch('builtins.input',return_value='UPGRADE'),patch('builtins.print') as output:
            legacy(False)
            launch.assert_called_once()
            self.mock_create_backup.assert_called_once_with(p['id'])
            self.mock_rotate.assert_called_once_with('snapshot')
            self.assertNotIn('fake',str(launch.call_args))
            self.assertNotIn('fake',str(output.call_args_list))
            self.assertTrue(any('LAN key unchanged' in str(msg) for msg in output.call_args_list))
            (Path(p['path'])/'api-key').write_text('rotated')
            with self.assertRaises(RuntimeError):check_replacement(p,'fake')
    def test_backup_failure_blocks_installer(self):
        p,menu,plan=self.original_sample()
        self.mock_create_backup.side_effect=OSError('out of space')
        with patch.object(c,'original_profile',return_value=p),patch.object(c,'download_installer'),patch.object(c,'preview',side_effect=[menu,plan]),patch.object(sp,'run') as install_cmd,patch('builtins.input',return_value='UPGRADE'):
            with self.assertRaises(OSError):legacy(False)
            install_cmd.assert_not_called()
            self.mock_rotate.assert_not_called()
    def test_installer_failure_keeps_backups(self):
        p,menu,plan=self.original_sample()
        with patch.object(c,'original_profile',return_value=p),patch.object(c,'download_installer'),patch.object(c,'preview',side_effect=[menu,plan]),patch.object(sp,'run',side_effect=RuntimeError('failed upgrade')),patch('builtins.input',return_value='UPGRADE'):
            with self.assertRaises(RuntimeError):legacy(False)
            self.mock_create_backup.assert_called_once_with(p['id'])
            self.mock_rotate.assert_not_called()
    def test_inline_auth(self):
        p,menu,plan=self.original_sample()
        inline=plan.replace('--env-file '+p['path']+'/api-key.env','-e KINDI_API_KEY=fake')
        self.assertTrue(verify_plan(inline,p))
        self.assertFalse(verify_plan(inline.replace('=fake','=none'),p))
    def test_plan_only(self):
        p,menu,plan=self.original_sample()
        with patch.object(c,'original_profile',return_value=p),patch.object(c,'download_installer'),patch.object(c,'preview',side_effect=[menu,plan,menu,plan]) as preview_fn,patch.object(sp,'run') as run_cmd,patch('builtins.input') as ask:
            legacy(True)
            ask.assert_not_called()
            self.mock_plan.assert_called_once_with(p['id'])
            self.mock_create_backup.assert_not_called()
            self.assertEqual(preview_fn.call_args.args[1],['--config','4','--ctx','16384','--port','8093','--lan'])
            ask.return_value='no'
            legacy(False)
            run_cmd.assert_not_called()
    def test_plan_checks(self):
        p,menu,plan=self.original_sample()
        self.assertTrue(verify_plan(plan,p))
        for original,replacement in [('0.0.0.0:','127.0.0.1:'),('16384','24576'),('DEVICES=0','DEVICES=1'),('bonsai2-4b','bonsai2-9b'),('docker stop kindi','docker stop kindi-2'),('8093:8093','8094:8093'),('pack-4b','pack-9b'),(p['path'],'/other')]:
            with self.assertRaises(ValueError):verify_plan(plan.replace(original,replacement),p)
        with self.assertRaises(ValueError):verify_plan(plan+'\n'+plan,p)
        self.assertEqual(config_args(menu.replace('4)','18)'),p)[1],'18')
        with self.assertRaises(ValueError):config_args(menu.replace('4B','9B'),p)
    def test_missing_auth(self):
        p,menu,plan=self.original_sample()
        with patch.object(c,'original_profile',return_value=p),patch.object(c,'download_installer'),patch.object(c,'preview',side_effect=[menu,plan.replace('--env-file','--other')]),patch('builtins.input') as ask:
            with self.assertRaises(ValueError):legacy(False)
            ask.assert_not_called()
    def test_original_inspection(self):
        with TemporaryDirectory() as tmp,patch.object(Path,'home',return_value=Path(tmp)),patch.object(c,'local'),patch.object(c,'run') as cmd:
            root=Path(tmp)/'.kindi';root.mkdir()
            (root/'install.json').write_text('{}')
            (root/'api-key').write_text('testcredential\n')
            d=dict(Name='/kindi',Id='abc',Config=dict(Image='kindi:0.9.5',Env=['KINDI_MODEL_NAME=bonsai2-4b','KINDI_PACK=/data/pack-4b','KINDI_CTX=16384','KINDI_HEAD=exact','CUDA_VISIBLE_DEVICES=0','KINDI_API_KEY=testcredential']),HostConfig=dict(PortBindings={'8093/tcp':[dict(HostIp='0.0.0.0',HostPort='8093')]}),Mounts=[dict(Source=str(root),Destination='/data')],State=dict(Status='running'))
            cmd.side_effect=[json.dumps([d]),'kindi']
            settings=original_profile()
            self.assertTrue(settings['key_ok'])
            self.assertNotIn('testcredential',str(settings))
            self.assertEqual(settings['model'],'bonsai2-4b')
    def test_opt_in_docker(self):
        with TemporaryDirectory() as tmp,patch.object(c,'LOGDIR',Path(tmp)),patch.object(sp,'run') as run_cmd:
            run_cmd.return_value.stdout='server failed\npassword=hidden_pwd'
            report([],[],None,self.ps[0])
            run_cmd.assert_not_called()
            data=report([],[],None,self.ps[0],True)
            self.assertIn('server failed',data)
            self.assertNotIn('hidden_pwd',data)
    def test_latest(self):
        with patch('urllib.request.urlopen') as request:
            reply=request.return_value.__enter__.return_value.read
            reply.return_value=b'{"tag_name":"v1.0.0"}'
            self.assertEqual(latest_release(),'1.0.0')
            for x in [b'{"tag_name":"1.0.1","draft":true}',b'{"tag_name":"1.0.1","prerelease":true}',b'{"tag_name":"v1.1.0-rc1"}',b'{}']:
                reply.return_value=x
                with self.assertRaises(ValueError):latest_release()
    def test_older_only(self):
        for v,expected in [('0.9.5',True),('0.10.0',False),('0.11.0',False),('cuda',False)]:
            self.assertEqual(available(dict(installed=v),'0.10.0'),expected)
        self.assertFalse(available(dict(installed='0.9.5'),None))
    def test_stopped(self):
        with TemporaryDirectory() as tmp,patch.object(c,'CACHE',Path(tmp)/'versions.json'):
            ps=[dict(image=IMAGE,image_id='sha256:aa',version='v1.0.0')]
            annotate(ps)
            stopped=[dict(image=IMAGE,image_id='sha256:aa'),dict(image=IMAGE,image_id='sha256:bb')]
            annotate(stopped)
            self.assertEqual(stopped[0]['installed'],'1.0.0')
            self.assertNotIn('installed',stopped[1])
    def test_card_order(self):
        from unittest.mock import MagicMock
        p=parse(dict(Id='641e077b9ccc',Name='/kindi',Config=dict(Image='kindi:0.9.5'),State=dict(Status='running'),HostConfig={}))
        annotate([p])
        app=App.__new__(App)
        app.ps=[p];app.gs=[];app.body=MagicMock()
        with patch.object(c,'label'),patch.object(c,'panel'),patch.object(c,'btn') as button:
            for latest,buttons in [('1.0.0',['Update','Details','Stop']),('0.9.5',['Details','Stop']),(None,['Details','Stop'])]:
                app.latest=latest
                button.reset_mock()
                app.draw(True)
                self.assertEqual([a.args[1] for a in button.call_args_list],buttons)
    def test_routing(self):
        p=dict(image='kindi:0.9.5',managed=False,name='kindi')
        with patch.object(c,'upgrade_dialog') as dialog:
            for target in (p,self.ps[0]):
                update_action(target)
                dialog.assert_called_with(target)

    def test_lan_upgrade_original(self):
        p,menu,plan=self.original_sample()
        for name in ('api-key','api-key.env'):(Path(p['path'])/name).unlink()
        p.update(bind=LOCAL,key_ok=False)
        with patch.object(c,'original_profile',return_value=p),patch.object(c,'download_installer'),patch.object(c,'preview',side_effect=[menu,plan,plan]),patch.object(sp,'run') as launch,patch('builtins.input',return_value='UPGRADE'),patch.object(c,'generate_key',return_value='z'*24),patch.object(c,'check_replacement') as check:
            legacy(False,dict(bind=LAN,bridge=True))
            args=launch.call_args.args[0]
            self.assertIn('--with-bridge',args)
            self.assertIn('--lan',args)
            self.assertNotIn('z'*24,str(args))
            self.assertEqual(check.call_args.args[1],'z'*24)
            self.assertEqual((Path(p['path'])/'api-key').stat().st_mode & 0o777,0o600)

    def test_settings_only(self):
        with TemporaryDirectory() as tmp:
            cid='f'*64
            obj=dict(Name='/kindi-secondary-9b',Id=cid,Image='unchanged',Config=dict(Image=IMAGE,Labels={LABEL:'GPU-demo1'},User='1000:1000',Env=['KINDI_MODEL=bonsai-9b','KINDI_CTX=262144']),State=dict(Status='running'),HostConfig=dict(PortBindings={'8093/tcp':[dict(HostIp=LOCAL,HostPort='8094')]}),Mounts=[dict(Source=tmp,Destination='/data')])
            def fake(*args,**kw):
                if args[1]=='inspect':return json.dumps([obj])
                return 'unchanged'
            with patch.object(c,'local'),patch.object(c,'run',fake),patch.object(sp,'run') as external,patch.object(c,'install_bridge') as bridge,patch.object(c,'create_checked',return_value='new') as create,patch.object(c,'generate_key',return_value='secret'),patch.object(c,'ready',return_value=True),patch.object(c,'backup_info',return_value=(None,dict(state='running'))),patch('builtins.input',return_value='UPDATE'):
                upgrade(cid,dict(bind=LOCAL,pull=False,bridge=True))
                create.assert_not_called()
                bridge.assert_called_once()
                self.mock_create_backup.assert_not_called()
                upgrade(cid,dict(bind=LAN,pull=False,bridge=True))
                self.mock_create_backup.assert_called_once_with(cid,keep_stopped=True)
                external.assert_not_called()
                self.assertEqual(bridge.call_count,2)
                settings,path,user,key,image=create.call_args.args
                self.assertEqual((settings['bind'],settings['port'],settings['gpu'],settings['ctx'],path,key,image),(LAN,'8094','GPU-demo1','262144',tmp,'secret','unchanged'))
                obj['HostConfig']['PortBindings']['8093/tcp'][0]['HostIp']=LAN
                obj['Config']['Env'].append('KINDI_API_KEY=test')
                upgrade(cid,dict(bind=LOCAL,pull=False,bridge=False))
                self.assertEqual(create.call_args.args[3],'')
                self.assertEqual(create.call_args.args[0]['bind'],LOCAL)

    def test_check_created(self):
        p=dict(self.p,bind=LAN)
        q=dict(p,path='/tmp/model',name='kindi-new',policy='unless-stopped')
        d=dict(Config=dict(Env=['KINDI_API_KEY=sample']))
        with patch.object(c,'run',return_value='id') as docker,patch.object(c,'inspect_server',return_value=(d,q)):
            self.assertEqual(create_checked(p,q['path'],'1:1','sample'),'id')
            self.assertNotIn('sample',str(docker.call_args))
            self.assertNotIn('KINDI_API_KEY',os.environ)
            with self.assertRaises(ValueError):create_checked(p,q['path'],'1:1','different')
            docker.assert_called_with('docker','rm','id')

    def test_bridge_profile(self):
        with TemporaryDirectory() as tmp,patch.object(Path,'home',return_value=Path(tmp)),patch.object(c,'local'),patch.object(c,'ready',return_value=True),patch.object(c,'bridge_entry',return_value=['fake']),patch.object(sp,'run') as start:
            p=dict(self.ps[0],port='8094',state='running',actual='12345',bind=LAN)
            with patch.object(c,'inspect_server',return_value=({'Config':{'Env':['KINDI_API_KEY=testprivate']}},p)):
                open_bridge(p['id'])
            env=start.call_args.kwargs['env']
            self.assertEqual(env['OPENAI_BASE_URL'],'http://127.0.0.1:8094/v1')
            profile=(Path(env['PI_CODING_AGENT_DIR'])/'models.json').read_text()
            self.assertNotIn('testprivate',profile)
            self.assertIn('bonsai2-9b',profile)
            self.assertIn('12345',profile)
            self.assertNotEqual(env['HOME'],tmp)
            self.assertFalse((Path(tmp)/'.kindi').exists())

    def test_generated_keys(self):
        a,b=generate_key(),generate_key()
        self.assertRegex(a,r'^[a-f0-9]{64}$')
        self.assertNotEqual(a,b)
        self.assertNotIn(a,clean('test '+a))
        for bind in (LAN,LOCAL):
            with TemporaryDirectory() as tmp,patch.object(c,'cards',return_value=self.gs),patch.object(c,'instances',return_value=[]),patch.object(c,'check',return_value=Path(tmp)/'model'),patch.object(c,'run',return_value=''),patch.object(sp,'run'),patch.object(c,'create_checked') as create:
                install(dict(self.p,bind=bind,start=False))
                key=create.call_args.args[-1]
                if bind==LAN:self.assertRegex(key,r'^[a-f0-9]{64}$')
                else:self.assertEqual(key,'')

    def test_existing_lan_key(self):
        for name in ['kindi','kindi-secondary-9b']:
            p=dict(self.ps[0],name=name,bind=LAN,state='exited')
            obj={'Config':{'Env':['KINDI_API_KEY=previous']}}
            with patch.object(c,'local'),patch.object(c,'inspect_server',return_value=(obj,p)):
                self.assertEqual(instance_key(p),'previous')
                for change in (dict(name='different'),dict(bind=LOCAL),dict(port='12345')):
                    with self.assertRaises(ValueError):instance_key(dict(p,**change))
                for value in ('','none','a\nb'):
                    obj['Config']['Env']=['KINDI_API_KEY='+value]
                    with self.assertRaises(ValueError):instance_key(p)

    def test_copy_expiration(self):
        from unittest.mock import MagicMock
        root=MagicMock()
        root._key_timer=None
        for value in ('other','same'):
            root.clipboard_clear.reset_mock()
            copy_secret(root,'same')
            root.clipboard_append.assert_called_with('same')
            delay,expire=root.after.call_args.args
            self.assertEqual(delay,60000)
            root.clipboard_get.return_value=value
            expire()
            self.assertEqual(root.clipboard_clear.call_count,2 if value=='same' else 1)

    def test_key_button(self):
        from unittest.mock import MagicMock
        root,w=MagicMock(),MagicMock()
        root._key_timer=None
        with patch.object(c,'panel'),patch.object(c,'label') as caption,patch.object(c,'btn') as button,patch.object(c,'background',side_effect=lambda w,read,finish:finish(read())),patch.object(c,'instance_key',return_value='sample-private-value') as read:
            key_controls(root,w,self.ps[0])
            read.assert_not_called()
            self.assertEqual(button.call_args.args[1],'Copy API key')
            button.call_args.args[2]()
            root.clipboard_append.assert_called_once_with('sample-private-value')
            self.assertNotIn('sample-private-value',str(caption.mock_calls))
            read.return_value=ValueError('sample-private-value')
            button.call_args.args[2]()
            root.clipboard_append.assert_called_once()
            self.assertNotIn('sample-private-value',str(caption.mock_calls))

    def test_network_dialogs(self):
        from unittest.mock import MagicMock
        from contextlib import ExitStack
        from types import SimpleNamespace
        interp=tk.Tcl()
        for g in self.gs:g['selectable']=True
        app=SimpleNamespace(gs=self.gs,ps=[],r=None)
        with ExitStack() as stack:
            def mock(mod,name,**kw):return stack.enter_context(patch.object(mod,name,**kw))
            sv,bv=tk.StringVar,tk.BooleanVar
            mock(tk,'StringVar',side_effect=lambda w,v:sv(interp,v))
            mock(tk,'BooleanVar',side_effect=lambda w,v:bv(interp,v))
            mock(tk,'Toplevel')
            mock(ttk,'Entry')
            mock(c,'label')
            mock(c,'panel')
            mock(c,'check',return_value='/home/test/9b')
            mock(messagebox,'askokcancel',return_value=True)
            mock(messagebox,'showerror',side_effect=AssertionError)
            buttons=mock(c,'btn')
            checks=mock(tk,'Checkbutton')
            combos=mock(ttk,'Combobox')
            term=mock(c,'terminal')
            for mode in ('--install','--upgrade','--legacy'):
                checks.reset_mock()
                if mode=='--install':App.create(app)
                else:upgrade_dialog(dict(self.ps[0],managed=mode=='--upgrade',name='kindi' if mode=='--legacy' else 'kindi-new'))
                network=combos.call_args.kwargs['textvariable']
                self.assertEqual(NETWORKS[network.get()],LOCAL)
                network.set(list(NETWORKS)[1])
                for call in checks.call_args_list:
                    if 'Bridge' in call.kwargs['text']:call.kwargs['variable'].set(True)
                    if 'image' in call.kwargs['text']:call.kwargs['variable'].set(False)
                buttons.call_args.args[2]()
                route,arg=term.call_args.args
                self.assertEqual(route,mode)
                opts=json.loads(arg)
                self.assertTrue(opts['bridge'])
                self.assertEqual(opts['bind'],LAN)
                if mode=='--upgrade':self.assertFalse(opts['pull'])

    def test_offline(self):
        from unittest.mock import MagicMock
        app=App.__new__(App)
        app.checking=False;app.ps=[];app.releases=queue.Queue();app.release_label=MagicMock()
        with patch.object(c,'latest_release',side_effect=TimeoutError):
            app.check_release()
            result=app.releases.get(timeout=2)
            app.releases.put(result)
            app.receive_release()
            self.assertIsNone(app.latest)
            self.assertFalse(app.checking)
    @unittest.skipUnless(os.environ.get('DISPLAY'),'Needs graphical session')
    def test_ui(self):
        for g in self.gs:g.update(selectable=True,driver='nvidia')
        root=tk.Tk();root.withdraw()
        with patch.object(App,'refresh'),patch.object(App,'check_release'):
            app=App(root)
            app.gs=self.gs;app.ps=self.ps
            app.draw(True);app.details(self.ps[0]);app.create()
            root.update_idletasks()
            root.destroy()

class BackupTests(unittest.TestCase):
    def setUp(self):
        import io
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.data=self.base/'data'
        self.data.mkdir()
        (self.data/'test').write_text('weights')
        (self.data/'api-key').write_text('private-example')
        with tarfile.open(self.base/'image.tar','w') as archive:
            entry=tarfile.TarInfo('manifest.json')
            entry.size=2
            archive.addfile(entry,io.BytesIO(b'[]'))
        self.cid='a'*64
        self.obj=dict(Name='/kindi',Id=self.cid,Image='sha256:'+'f'*64,Config=dict(Image='kindi:0.9.5',Env=['KINDI_API_KEY=private-example']),State=dict(Status='running'),HostConfig={},Mounts=[dict(Source=str(self.data),Destination='/data')])
        (self.base/'docker').write_text('''#!/bin/sh
echo "$*" >> "$FAKE/calls"
case "$1 $2" in
  "inspect --type") cat "$FAKE/info";;
  "image inspect") echo 10240;;
  "image save") cat "$FAKE/image.tar";;
  "stop "*) sed -i 's/running/exited/' "$FAKE/info";;
  "start "*) sed -i 's/exited/running/' "$FAKE/info";;
  *) exit 7;;
esac
''')
        (self.base/'docker').chmod(0o700)
        self.set_state('running')
        for m in [patch.dict(os.environ,PATH=str(self.base)+':'+os.environ['PATH'],FAKE=str(self.base)),
                  patch.object(c,'BACKUPS',self.base/'backups'),patch.object(c,'RESERVE',0),
                  patch.object(c,'DEFAULT_ROOT',self.base/'backups'),patch.object(c,'PREFS',self.base/'backup.json'),
                  patch.object(c,'STATE_DIR',self.base/'state'),patch.object(c,'ACTIVE_MOUNT',None),
                  patch.object(c,'KEEP',2),patch.object(c,'CLEANUP',True),patch.object(c,'REUSE',True)]:
            m.start();self.addCleanup(m.stop)
    def set_state(self,state):
        self.obj['State']['Status']=state
        (self.base/'info').write_text(json.dumps([self.obj]))
    def calls(self):
        return (self.base/'calls').read_text()
    def test_preflight_no_disruption(self):
        backup_plan(self.cid)
        self.assertFalse(c.BACKUPS.exists())
        self.assertNotIn('stop ',self.calls())
        self.assertNotIn('image save',self.calls())
        self.assertFalse(list(self.base.glob('.kc-check-*')))
    def test_full_backup_rotation(self):
        first=create_backup(self.cid)
        verify_snapshot(first)
        self.assertEqual(first.stat().st_mode&0o777,0o700)
        self.assertEqual((first/'container.json').stat().st_mode&0o777,0o600)
        with tarfile.open(first/'data.tar') as arc:
            self.assertEqual(arc.extractfile('./test').read(),b'weights')
            self.assertEqual(arc.extractfile('./api-key').read(),b'private-example')
        manual=first.parent/'my-files';manual.mkdir()
        (manual/'note').write_text('keep')
        symlink=first.parent/'20261201-111111-aaaaaaaaaaaa';symlink.symlink_to(manual)
        second=create_backup(self.cid)
        third=create_backup(self.cid)
        self.assertTrue(first.exists())
        rotate(third)
        self.assertFalse(first.exists())
        self.assertTrue(symlink.is_symlink())
        self.assertTrue((manual/'note').exists())
        self.assertEqual(self.calls().count('image save'),1)
        self.assertEqual(self.calls().count('stop '),3)
        self.assertEqual(self.calls().count('start '),3)
        verify_snapshot(second);verify_snapshot(third)
    def test_disk_full(self):
        with patch.object(c,'RESERVE',2**62),self.assertRaises(OSError):create_backup(self.cid)
        self.assertNotIn('stop ',self.calls())
    def test_failed_archive_restarts(self):
        def fail(cmd,path):
            if cmd[0]=='tar':raise OSError('simulated full disk')
            shutil.copyfile(self.base/'image.tar',path)
        with patch.object(c,'stream_archive',side_effect=fail),self.assertRaises(OSError):create_backup(self.cid)
        self.assertIn('start ',self.calls())
        self.assertFalse(list((c.BACKUPS/'kindi').iterdir()))
    def test_stopped_remains_stopped(self):
        self.set_state('exited')
        verify_snapshot(create_backup(self.cid))
        self.assertNotIn('stop ',self.calls())
        self.assertNotIn('start ',self.calls())
    def test_corruption_preserves_old(self):
        old,middle,new=[create_backup(self.cid) for i in range(3)]
        with (middle/'data.tar').open('r+b') as f:f.write(b'X')
        rotate(new)
        self.assertTrue(old.exists())
        with self.assertRaises(ValueError):verify_snapshot(middle)
    def test_overlap(self):
        with patch.object(c,'BACKUPS',self.data/'backup'),self.assertRaises(ValueError):backup_plan(self.cid)

    def test_copy_and_protection(self):
        first=create_backup(self.cid)
        info=metadata(first)
        dest=self.base/'external';dest.mkdir()
        store_settings(str(dest),False,3,0,True,False)
        self.assertEqual(history_rows(c.DEFAULT_ROOT)[0][0][0],first)
        manage_snapshot('Protect',first,info)
        self.assertTrue(protected(first))
        with self.assertRaises(ValueError):manage_snapshot('Delete',first,info)
        manage_snapshot('Copy',first,info,str(dest))
        other=dest/'kindi'/first.name
        self.assertTrue(protected(other))
        verify_snapshot(other)
        with self.assertRaises(FileExistsError):manage_snapshot('Copy',first,info,str(dest))
        manage_snapshot('Unprotect',other,info)
        manage_snapshot('Delete',other,info)
        self.assertFalse(other.exists());verify_snapshot(first)
    def test_change_default(self):
        dest=self.base/'new';dest.mkdir()
        store_settings(str(dest),False,3,0,False,False)
        configure()
        self.assertEqual(c.KEEP,3);self.assertFalse(c.REUSE);self.assertFalse(c.CLEANUP)
        self.assertEqual(create_backup(self.cid).parent.parent,dest)
        self.assertEqual(c.PREFS.stat().st_mode&0o777,0o600)
    def test_missing_network(self):
        dest=self.base/'nas';dest.mkdir()
        with self.assertRaises(ValueError):store_settings(str(dest),True,2,0,True,True)
        with patch.object(c,'mount_info',return_value=dict(fs='cifs',identity='share')):
            store_settings(str(dest),True,2,0,True,True)
            configure()
            candidate=create_backup(self.cid)
            self.assertTrue(candidate.exists())
        before=self.calls().count('stop ')
        with self.assertRaises(OSError):create_backup(self.cid)
        self.assertEqual(self.calls().count('stop '),before)
        with self.assertRaises(OSError):manage_snapshot('Delete',candidate,metadata(candidate))
        self.assertTrue(candidate.exists())
    def test_lock_and_checks(self):
        with operation_lock(),self.assertRaises(RuntimeError):store_settings(str(c.DEFAULT_ROOT),False,2,0,True,True)
        with self.assertRaises(ValueError):store_settings(str(c.DEFAULT_ROOT),False,0,0,True,True)
        with self.assertRaises(ValueError):location_test('smb://example/share',True)
    def test_keep_one_plus_pin(self):
        first=create_backup(self.cid)
        manage_snapshot('Protect',first,metadata(first))
        second=create_backup(self.cid);third=create_backup(self.cid)
        with patch.object(c,'KEEP',1):rotate(third)
        self.assertTrue(first.exists());self.assertFalse(second.exists())
        self.assertTrue(third.exists())
    def test_no_hardlinks(self):
        first=create_backup(self.cid)
        with patch.object(c.os,'link',side_effect=OSError('unsupported')):
            other=create_backup(self.cid)
        self.assertNotEqual((first/'image.tar').stat().st_ino,(other/'image.tar').stat().st_ino)
    def test_disabled_cleanup(self):
        old,second,new=[create_backup(self.cid) for _ in range(3)]
        with patch.object(c,'CLEANUP',False):rotate(new)
        self.assertTrue(old.exists())


class ContextBuildTests(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(tokens('Custom','81,920'),'81920')
        self.assertEqual(tokens('Default',''),'24576')
        self.assertEqual(tokens('Maximum',''),'262144')
        for bad in ['-100','511','262145','foo']:
            with self.assertRaises(ValueError):tokens('Custom',bad)
        self.assertIn('86,272',context_caption(dict(ctx='262144',actual='86272')))
    def test_build_shim(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=root/'.kindi/src-1.0.0'
            file=src/'docker/Dockerfile'
            file.parent.mkdir(parents=True)
            original='FROM ubuntu\nRUN export UV_PYTHON_INSTALL_DIR=/opt/kindi-python UV_NO_CACHE=1 && /tmp/uv pip install torch\n'
            file.write_text(original)
            docker=root/'docker'
            docker.write_text('#!/bin/sh\nif [ "$1" = build ]; then echo "$@"; cat; else echo passthrough; fi\n')
            docker.chmod(0o700)
            with patch.dict(os.environ,HOME=tmp,PATH=tmp+':'+os.environ['PATH']):
                env=installer_environment(root)
                out=sp.run(['docker','build','-q','--label','kindi.source=b4c3fb66ab8f','-t','kindi:1.0.0','-f',str(file),str(src)],capture_output=True,text=True,env=env,check=True)
                self.assertIn('-f - ',out.stdout)
                for opt in ['UV_HTTP_TIMEOUT=300','UV_CONCURRENT_DOWNLOADS=2','UV_HTTP_RETRIES=5','UV_NO_CACHE=1']:
                    self.assertIn(opt,out.stdout)
                self.assertEqual(file.read_text(),original)
                self.assertEqual(sp.check_output(['docker','ps'],env=env,text=True).strip(),'passthrough')
                self.assertIsNone(tuned_build(['build','-t','other:1.0.0','-f',str(file),str(src)]))
    def example(self,tmp,managed=False):
        label={LABEL:'GPU-fake'} if managed else {}
        image=IMAGE if managed else 'kindi:0.9.5'
        gpu={'DeviceIDs':['GPU-fake']} if managed else {'Count':-1}
        model='KINDI_MODEL=bonsai-2b' if managed else 'KINDI_MODEL_NAME=bonsai2-4b'
        return dict(Name='/kindi-test' if managed else '/kindi',Id='a'*64,Image='sha256:old',Config=dict(Image=image,Labels=label,User='1000:1000',Cmd=['serve'],Env=[model,'KINDI_API_KEY=secret-value','CUDA_VISIBLE_DEVICES=0','KINDI_CTX=16384']),State=dict(Status='running'),HostConfig=dict(RestartPolicy=dict(Name='unless-stopped'),DeviceRequests=[gpu],PortBindings={'8093/tcp':[dict(HostIp='0.0.0.0',HostPort='8093')]}),Mounts=[dict(Source=tmp,Destination='/data')])
    def test_no_pull_and_key(self):
        for managed in [True,False]:
            with TemporaryDirectory() as tmp:
                d=self.example(tmp,managed)
                env=Path(tmp)/'env'
                cmd=context_command(d,parse(d),'262144',env)
                self.assertIn('--pull=never',cmd)
                self.assertIn('device=GPU-fake' if managed else 'all',cmd)
                self.assertIn('0.0.0.0:8093:8093',cmd)
                self.assertNotIn('secret-value',str(cmd))
                self.assertEqual(env.stat().st_mode&0o777,0o600)
                self.assertIn('KINDI_CTX=262144',env.read_text())
                self.assertNotIn('16384',env.read_text())
    def test_replace_and_recover(self):
        for ok in [True,False]:
            with TemporaryDirectory() as tmp:
                d=self.example(tmp)
                calls=[]
                def fake(*a,**kw):
                    calls.append(a)
                    if a[1:3]==('inspect','--type'):
                        obj=json.loads(json.dumps(d))
                        if a[-1]=='new':
                            obj['Id']='new'
                            obj['Config']['Env'][-1]='KINDI_CTX=262144'
                        return json.dumps([obj])
                    if a[1:3]==('image','inspect'):
                        if '--format' in a:return d['Image']
                        return json.dumps([dict(Id=d['Image'],Config={})])
                    if a[1]=='create':return 'new'
                    if '{{.State.Status}}' in a:return 'running'
                    return 'false'
                with patch.object(c,'run',fake),patch.object(c,'original_profile'),patch.object(c,'local'),patch('builtins.input',return_value='APPLY'),patch.object(c,'ready',return_value=ok):
                    if ok:
                        adjust_context(d['Id']+':262144')
                        self.assertEqual(calls[-1],('docker','start','new'))
                    else:
                        with self.assertRaises(RuntimeError):adjust_context(d['Id']+':262144')
                        self.assertEqual(calls[-1],('docker','start',d['Id']))
                    self.assertFalse(any(a[1] in ('pull','build','rm') for a in calls))

class StartupTests(unittest.TestCase):
    def setUp(self):
        self.a,self.b,self.third=[dict(p,gpu='GPU-demo1',policy='unless-stopped',state='exited',compose=False) for p in sample()[1]]
    def test_three_always(self):
        self.a['policy']='always'
        for choice in (self.b,self.third):
            with self.assertRaisesRegex(ValueError,self.a['name']):guard(dict(choice,policy='always'),[self.a])
            with self.assertRaises(ValueError):guard(choice,[self.a])
            guard(dict(choice,policy='no'),[self.a],True)
    def test_always_and_remember(self):
        for state in ('running','exited','created'):
            with self.assertRaises(ValueError):guard(dict(self.b,policy='always'),[dict(self.a,state=state)])
    def test_remember_swap(self):
        self.a['state']='running'
        guard(self.b,[self.a,self.third])
        for state in ACTIVE:
            with self.assertRaises(ValueError):guard(self.b,[dict(self.a,state=state)],True)
        self.a['state']='exited'
        guard(self.b,[self.a,self.third],True)
    def test_manual_still_blocks_live_overlap(self):
        with self.assertRaises(ValueError):guard(dict(self.a,policy='no'),[dict(self.b,state='running',policy='no')],True)
    def test_two_cards(self):
        first=dict(self.a,policy='always',state='running',gpu='0',pci_order=True)
        with patch.object(c,'run',return_value='0, GPU-demo1, 00000000:04:00.0\n1, GPU-demo0, 00000000:01:00.0'):
            resolve_cards([first])
        guard(dict(self.b,policy='always'),[first],True)
        with self.assertRaises(ValueError):guard(dict(self.b,gpu='GPU-demo0'),[first],True)
    def test_unknown(self):
        with self.assertRaises(ValueError):guard(self.b,[dict(self.a,gpu='all / unknown',state='running')],True)
    def test_save_blocked(self):
        from contextlib import nullcontext
        with patch.object(c,'operation_lock',nullcontext),patch.object(c,'instances',return_value=[self.a,self.b]),patch.object(c,'run') as cmd:
            with self.assertRaises(ValueError):save_policy(self.a,'always')
            cmd.assert_not_called()
    def test_save_manual(self):
        from contextlib import nullcontext
        with patch.object(c,'operation_lock',nullcontext),patch.object(c,'instances',return_value=[self.a,self.b]),patch.object(c,'run') as cmd,patch.object(c,'record'),patch.object(c,'inspect_server',return_value=({},dict(self.a,policy='no'))):
            save_policy(self.a,'no')
            cmd.assert_called_once_with('docker','update','--restart=no',self.a['id'])
    def test_create_policy(self):
        for mode in POLICIES:
            args=command(dict(self.a,slug='example',policy=mode),'/tmp/demo','1:1')
            self.assertEqual(args[args.index('--restart')+1],mode)
        self.a.pop('policy')
        args=command(dict(self.a,slug='example'),'/tmp/demo','1:1')
        self.assertIn('unless-stopped',args)


class MonitorTests(unittest.TestCase):
    def collect(self,monitor):
        end=time.monotonic()+4
        while time.monotonic()<end:
            result=monitor.read()
            if result is not None:return result
            time.sleep(.01)
        self.fail('Probe did not finish')

    def test_hung_probe_and_recovery(self):
        monitor=Monitor([sys.executable,'-c','import time; time.sleep(60)'],limit=.15)
        monitor.start()
        child=monitor.proc
        monitor.start()
        self.assertIs(child,monitor.proc)
        with self.assertRaises(TimeoutError):self.collect(monitor)
        self.assertIsNone(monitor.proc)
        child.wait(timeout=2)
        self.assertTrue(child.stdout.closed)
        monitor.argv=[sys.executable,'-c','print("[[], [], null, true]")']
        monitor.limit=3
        monitor.start()
        self.assertEqual(self.collect(monitor),[[],[],None,True])
        self.assertFalse(monitor.pending)

    def test_failed_probe(self):
        m=Monitor([sys.executable,'-c','raise SystemExit(4)'])
        m.start()
        with self.assertRaisesRegex(RuntimeError,'exit 4'):self.collect(m)
        self.assertIsNone(m.proc)

    def test_many_idle_cycles(self):
        app=App.__new__(App)
        app.gs,app.ps=sample()
        app.latest=None
        edits=[]
        app.build_cards=lambda online:edits.append(online)
        with patch.object(c,'paint_gpu',new=lambda widgets,g:None):
            for i in range(17280):
                app.gs[0].update(temp=str(i%60),used=i%6144,load=str(i%100))
                app.draw(True)
            self.assertEqual(edits,[True])
            app.ps[0]['state']='exited'
            app.draw(True)
            self.assertEqual(edits,[True,True])

    def test_probe_does_not_block_action(self):
        app=App.__new__(App)
        app.busy=False;app.q=queue.Queue()
        app.monitor=Monitor([sys.executable,'-c','import time;time.sleep(60)'])
        app.refresh()
        child=app.monitor.proc
        app.work(lambda:'action complete')
        self.assertEqual(app.q.get(timeout=2),'action complete')
        child.wait(timeout=2)
        self.assertIsNone(app.monitor.proc)

    def test_stale_status_retries(self):
        from unittest.mock import MagicMock
        app=App.__new__(App)
        app.r=MagicMock();app.monitor=MagicMock();app.status=MagicMock()
        app.previous_warning=None;app.add=MagicMock();app.busy=False
        app.heartbeat=[0];app.releases=queue.Queue()
        app.monitor.read.side_effect=TimeoutError('simulated timeout')
        with patch.object(c,'record') as log:
            app.poll()
            self.assertIn('simulated timeout',log.call_args.args[0])
            self.assertEqual(app.r.after.call_args.args[0],150)
            app.monitor.proc=None
            app.timer()
            app.monitor.start.assert_called_once()
            self.assertEqual(app.r.after.call_args.args[0],5000)

    def test_wake_refresh(self):
        from unittest.mock import MagicMock
        app=App.__new__(App)
        app.r=MagicMock();app.refresh=MagicMock()
        app.r.state.return_value='iconic'
        app.timer()
        app.refresh.assert_not_called()
        app.last_refresh=time.monotonic()-600
        app.resume(MagicMock(widget=app.r))
        app.refresh.assert_called_once()


class DeleteTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.data=self.root/'models'/'test9b';self.data.mkdir(parents=True)
        (self.data/'model').write_text('weights')
        mark_folder(self.data)
        self.d=dict(Id='a'*64,Name='/kindi-test9b',Image='sha256:abc',State=dict(Status='running'),
            Config=dict(Image=IMAGE,Labels={LABEL:'GPU-card'},Env=['KINDI_MODEL=bonsai-9b','KINDI_CTX=262144']),
            HostConfig=dict(PortBindings={'8093/tcp':[dict(HostIp=LAN,HostPort='8094')]}),
            Mounts=[dict(Type='bind',Source=str(self.data),Destination='/data')])
        self.spec=dict(parse(self.d),trash=False,backup=True)
        self.calls=[];self.shared=False
        for m in [patch.object(c,'local'),patch.object(c,'run',side_effect=self.fake),patch.object(c,'backup_plan'),
                  patch.object(c,'create_backup',side_effect=self.backup),patch.object(c,'PREFS',self.root/'config'/'prefs'),
                  patch.object(c,'STATE_DIR',self.root/'state'),patch('builtins.input',return_value='DELETE')]:
            m.start();self.addCleanup(m.stop)
    def fake(self,*args,**kw):
        self.calls.append(args)
        if args[0]=='gio':return ''
        if args[1]=='inspect':
            if self.shared and args[-1]=='b'*64:
                return json.dumps([dict(self.d,Id='b'*64,Name='/kc-backup-previous')])
            return json.dumps([self.d])
        if args[1]=='ps':return 'b'*64 if self.shared else ''
        if args[1]=='stop':self.d['State']['Status']='exited'
        return ''
    def backup(self,cid,keep_stopped):
        self.assertTrue(keep_stopped)
        self.calls.append(('verified',cid))
        self.d['State']['Status']='exited'
    def test_cancel(self):
        with patch('builtins.input',return_value='kindi'):delete_instance(self.spec)
        self.assertEqual(len(self.calls),1)
        c.create_backup.assert_not_called()
    def test_default(self):
        maintenance('--delete',json.dumps(self.spec))
        self.assertEqual(self.calls[-1],('docker','rm',self.d['Id']))
        self.assertIn(('verified',self.d['Id']),self.calls)
        self.assertEqual((self.data/'model').read_text(),'weights')
    def test_no_backup(self):
        delete_instance(dict(self.spec,backup=False))
        self.assertIn(('docker','stop',self.d['Id']),self.calls)
        self.assertEqual(self.calls[-1],('docker','rm',self.d['Id']))
        c.create_backup.assert_not_called()
    def test_stopped(self):
        self.d['State']['Status']='created'
        delete_instance(dict(self.spec,state='created',backup=False))
        self.assertFalse(any(x[1]=='stop' for x in self.calls))
        self.assertEqual(self.calls[-1],('docker','rm',self.d['Id']))
    def test_backup_error(self):
        c.create_backup.side_effect=OSError('disk full')
        with self.assertRaises(OSError):delete_instance(self.spec)
        self.assertFalse(any(x[1]=='rm' for x in self.calls))
    def test_wrong_target(self):
        for k,v in [('id','b'*64),('path','/other'),('port','8095'),('name','kindi-different'),('state','exited')]:
            with self.assertRaises(ValueError):delete_instance(dict(self.spec,**{k:v}))
        c.create_backup.assert_not_called()
    def test_compose(self):
        self.d['Config']['Labels']['com.docker.compose.project']='demo'
        with self.assertRaises(ValueError):delete_instance(self.spec)
    def test_shared_data(self):
        self.shared=True
        with self.assertRaisesRegex(ValueError,'also mounted'):delete_instance(dict(self.spec,trash=True))
        c.create_backup.assert_not_called()
    def test_unmarked_delete_blocked_before_stop(self):
        (self.data/MARKER).unlink()
        with self.assertRaises(ValueError):delete_instance(dict(self.spec,trash=True))
        c.create_backup.assert_not_called()
        self.assertFalse(any(a[1] in ('stop','rm','trash') for a in self.calls))

    def test_trash_optional_backup(self):
        delete_instance(dict(self.spec,trash=True,backup=False))
        c.create_backup.assert_not_called()
        self.assertEqual(self.calls[-1],('gio','trash','--',str(self.data)))
    def test_trash_after_remove(self):
        delete_instance(dict(self.spec,trash=True))
        self.assertEqual(self.calls[-1],('gio','trash','--',str(self.data)))
        self.assertIn(('docker','rm',self.d['Id']),self.calls[:-1])
    def test_remove_failure(self):
        def fail(*args,**kw):
            if args[1]=='rm':raise RuntimeError('Docker refused')
            return self.fake(*args,**kw)
        c.run.side_effect=fail
        with self.assertRaises(RuntimeError):delete_instance(dict(self.spec,trash=True))
        self.assertEqual(self.calls[-1],('docker','start',self.d['Id']))
        self.assertFalse(any(x[0]=='gio' for x in self.calls))
    def test_protected_original(self):
        self.d['Name']='/kindi'
        self.d['Config'].update(Image='kindi:1.0.0',Labels={})
        with patch('builtins.input',return_value='DELETE'),patch.object(c,'original_profile',return_value=dict(id=self.d['Id'])):
            with self.assertRaises(ValueError):delete_instance(dict(parse(self.d),backup=True,trash=True))
            delete_instance(dict(parse(self.d),backup=True,trash=False))
            self.assertEqual(self.calls[-1],('docker','rm',self.d['Id']))


    def test_purge_order(self):
        m={'instance':self.spec['name']}
        target=self.root/'archive'
        with patch.object(c,'matching_backups',return_value=([(target,m)],[])),patch.object(c,'ensure_selection'),patch.object(c,'protected',return_value=False),patch.object(c,'remove_files',side_effect=lambda *a:self.calls.append(('purge',*a))):
            delete_instance(dict(self.spec,trash=True,purge=True,backup=False))
        self.assertEqual(self.calls[-1],('purge',target,m))
        self.assertEqual(self.calls[-2][0],'gio')
    def test_failed_trash_keeps_backups(self):
        def fail(*args,**kw):
            if args[0]=='gio':raise OSError('No trash')
            return self.fake(*args,**kw)
        c.run.side_effect=fail
        with patch.object(c,'matching_backups',return_value=([(self.root,{})],[])),patch.object(c,'ensure_selection'),patch.object(c,'protected',return_value=False),patch.object(c,'remove_files') as remove:
            with self.assertRaisesRegex(RuntimeError,"No backups removed"):delete_instance(dict(self.spec,trash=True,purge=True,backup=False))
            remove.assert_not_called()
    def test_same_name_different_backup(self):
        rows=[]
        for i in range(4):
            path=self.root/str(i);path.mkdir()
            d=json.loads(json.dumps(self.d))
            if i==3:d['Id']='f'*64
            if i==1:d['Mounts'][0]['Source']='/different'
            raw=json.dumps([d]).encode()
            (path/'container.json').write_bytes(raw)
            m=dict(instance=self.spec['name'],sha256={'container.json':hashlib.sha256(raw).hexdigest()})
            rows.append((path,m,i==2))
        with patch.object(c,'history_rows',return_value=(rows,None)):
            matches,skipped=matching_backups(self.spec)
        self.assertEqual(len(skipped),3)
        self.assertEqual(matches,[rows[0][:2]])

image_inventory_original=image_inventory

class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.base=self.home/'Kindi'
        self.other=self.home/'ExtraModels'/'secondary-9b'
        self.live=self.base/'primary-9b'
        self.old=self.base/'orphan-4b'
        for folder in (self.live,self.old,self.other,self.base/'bonsai-4b'):
            (folder/'models').mkdir(parents=True)
            mark_folder(folder)
            (folder/'models'/'test.gguf.part').write_text('weights')
        (self.base/'personal').mkdir()
        (self.base/'symlink').symlink_to(self.old)
        self.ds=[dict(id=i*64,name=n,state=state,image='sha256:'+i*64,tag=IMAGE,labels={LABEL:'GPU-test'},mounts=[(p,'/data')])
            for i,n,state,p in [('a','kindi-primary-9b','running',self.live),('b','kindi-secondary-9b','exited',self.other),('c','kc-backup-d3e000000000-1700000000','exited',self.other)]]
        self.images=[('sha256:'+i*64,['kindi:'+i],10000) for i in 'abcd']
        for mock in [patch.object(c,'BASE',self.base),patch.object(Path,'home',return_value=self.home),patch.object(c,'STATE_DIR',self.home/'state'),patch.object(c,'PREFS',self.home/'cfg'/'prefs'),patch.object(c,'history_rows',return_value=([],0)),patch.object(c,'docker_inventory',return_value=self.ds),patch.object(c,'image_inventory',return_value=self.images),patch.object(c,'record'),patch.object(c,'run')]:
            mock.start();self.addCleanup(mock.stop)
    def scan(self, extra=None):
        rows,errors=storage_scan(extra);self.assertFalse(errors)
        return {x['key']:x for x in rows}
    def test_observed_layout(self):
        rows=self.scan()
        self.assertTrue(rows[str(self.old)]['enabled'])
        self.assertTrue(rows[str(self.base/'bonsai-4b')]['enabled'])
        self.assertNotIn(str(self.base/'symlink'),rows)
        self.assertFalse(rows[str(self.base/'personal')]['enabled'])
        self.assertFalse(rows[str(self.live)]['enabled'])
        self.assertFalse(rows[str(self.other)]['enabled'])
        self.assertIn('kc-backup-',rows[str(self.other)]['state'])
        self.assertTrue(rows['c'*64]['enabled'])
        self.assertFalse(rows['sha256:'+'c'*64]['enabled'])
        self.assertTrue(rows['sha256:'+'d'*64]['enabled'])
    def test_unmounted_extra_parent_requires_opt_in(self):
        extra_parent=self.other.parent
        orphan=extra_parent/'orphan-2b'
        orphan.mkdir()
        (orphan/'model.gguf').write_text('fixture')
        self.assertNotIn(str(orphan),self.scan())
        self.assertFalse(self.scan(extra_parent)[str(orphan)]['enabled'])
        mark_folder(orphan)
        self.assertTrue(self.scan(extra_parent)[str(orphan)]['enabled'])
        self.assertFalse(self.scan(extra_parent)[str(self.other)]['enabled'])
        self.assertNotIn(str(orphan),self.scan())
    def test_foreign_model_and_copied_marker_protected(self):
        foreign=self.base/'foreign'
        foreign.mkdir()
        (foreign/'test.gguf').write_text('fixture')
        self.assertFalse(self.scan()[str(foreign)]['enabled'])
        shutil.copy(self.old/MARKER,foreign/MARKER)
        self.assertFalse(self.scan()[str(foreign)]['enabled'])
        (foreign/MARKER).unlink()
        (foreign/MARKER).symlink_to(self.old/MARKER)
        self.assertFalse(self.scan()[str(foreign)]['enabled'])

    def test_marker_removed_after_scan(self):
        item=self.scan()[str(self.old)]
        (self.old/MARKER).unlink()
        with self.assertRaises(ValueError):clean_storage([item])
        c.run.assert_not_called()

    def test_recovery_only(self):
        clean_storage([self.scan()['c'*64]])
        c.run.assert_called_once_with('docker','rm','c'*64,timeout=90)
        self.assertTrue(self.other.exists())
    def test_new_dependency(self):
        selected=self.scan()[str(self.old)]
        self.ds[1]['mounts']=[(self.old/'models','/data')]
        with self.assertRaises(ValueError):clean_storage([selected])
        c.run.assert_not_called()
    def test_unrelated_folder(self):
        with self.assertRaises(ValueError):clean_storage([self.scan()[str(self.base/'personal')]])
        c.run.assert_not_called()
    def test_image_now_used(self):
        selected=self.scan()['sha256:'+'d'*64]
        self.ds[0]['image']=selected['key']
        with self.assertRaises(ValueError):clean_storage([selected])
        c.run.assert_not_called()
    def test_image_target(self):
        clean_storage([self.scan()['sha256:'+'d'*64]])
        c.run.assert_called_once_with('docker','image','rm','--no-prune','sha256:'+'d'*64,timeout=120)
    def test_link_accounting(self):
        a=dict(kind='Backup',files=[(1,2,4000,2)])
        self.assertEqual(disk_estimate([a]),0)
        self.assertEqual(disk_estimate([a,a]),4000)
    def test_protected_backup(self):
        root=self.home/'backup';root.mkdir()
        c.history_rows.return_value=([(root,dict(sizes={'archive':43}),True)],0)
        item=self.scan()[str(root)]
        with self.assertRaises(ValueError):clean_storage([item])
    def test_unrelated_images(self):
        with patch.object(c,'run',side_effect=['id1 id2 id3',json.dumps([dict(Id='sha256:'+i*64,RepoTags=tags,Config=cfg,Size=12) for i,tags,cfg in [('a',['ubuntu:latest'],{}),('b',[],{}),('c',[IMAGE],{})]])]):
            self.assertEqual(list(image_inventory_original()),[('sha256:'+'c'*64,[IMAGE],12)])


if __name__=='__main__':unittest.main()
