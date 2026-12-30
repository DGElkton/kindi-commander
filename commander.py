#!/usr/bin/python3
"""Kindi Commander for Ubuntu."""
import signal, csv, secrets, http.client, json, os, queue, re, shutil, socket, tempfile
import subprocess as sp
import sys, threading, time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

IMAGE='ghcr.io/ahtx/kindi:cuda'
LABEL='io.kindi-commander.gpu'
MODELS=['bonsai-2b','bonsai-4b','bonsai-9b']
BASE=Path.home()/'Kindi'
SCRIPT=str(Path(__file__).resolve())

import errno, platform, traceback
if os.name=='posix':import pty
LOGDIR=Path.home()/'.local/state/kindi-commander'
VERSION='0.3.0~beta3'
TITLE='Kindi Commander v'+VERSION
PRIVATE=re.compile(r'(?i)authorization|bearer\s|api[ _-]?key|password|passwd|secret|access[ _-]?token|token\s*["\x27]?\s*[:=]|credential|cookie|private key|://[^/\s]+@|\b(?:sk-|ghp_|github_pat_|hf_)[A-Za-z0-9_-]+|[?&](?:key|sig|auth)=|(?:prompt|messages?|content|completion|response|input)\s*["\x27]?\s*[:=]')
def clean(line):
    line=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',line)
    line=''.join(c for c in line if c.isprintable() or c=='\t')
    if PRIVATE.search(line) or re.search(r'[A-Za-z0-9_+=-]{32,}',line):
        return '[potentially sensitive line omitted]'
    return line.replace(str(Path.home())+'/', '~/')[:1500]

def record(message,file='commander.log',required=False):
    import fcntl
    try:
        LOGDIR.mkdir(parents=True,mode=0o700,exist_ok=True)
        path=LOGDIR/file
        with (LOGDIR/'write.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX if required or threading.current_thread() is not threading.main_thread() or len(sys.argv)>1 else fcntl.LOCK_EX|fcntl.LOCK_NB)
            if path.exists() and path.stat().st_size>524288:
                path.replace(LOGDIR/(file+'.1'))
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600),'a',encoding='utf8') as f:
                for line in str(message).splitlines():
                    if line.strip():print(time.strftime('%Y-%m-%d %H:%M:%S'),clean(line),file=f)
    except OSError:
        if required:raise

def history(file,count):
    rows=[]
    for name in (file+'.1',file):
        try:rows.extend((LOGDIR/name).read_text(errors='replace').splitlines())
        except FileNotFoundError:pass
    return '\n'.join(rows[-count:]) or 'No entries yet.'

def capture(argv):
    # Only child output goes through this PTY. The real terminal handles keyboard input.
    master,slave=pty.openpty()
    try:
        try:proc=sp.Popen(argv,stdout=slave,stderr=slave)
        finally:os.close(slave)
        pending=b''
        while True:
            try:chunk=os.read(master,8192)
            except OSError as e:
                if e.errno==errno.EIO:break
                raise
            if not chunk:break
            sys.stdout.buffer.write(chunk);sys.stdout.buffer.flush()
            lines=(pending+chunk).replace(b'\r',b'\n').split(b'\n')
            pending=lines.pop()
            if len(pending)>65536:pending=b'[long output omitted]'+b' '*65536
            rows=[x.decode('utf8','replace') for x in lines if x.strip()]
            if rows:record('\n'.join(rows),'maintenance.log')
        if pending:record(pending.decode('utf8','replace'),'maintenance.log')
        return proc.wait()
    finally:os.close(master)

def logged_operation(mode,value):
    label={'--advanced':'Official group installer','--refresh-image':'Refresh CUDA image','--delete':'Delete instance','--context':'Adjust context','--backup':'Instance backup','--legacy':'Original installer','--plan':'Original installer dry run','--install':'New instance','--upgrade':'Container update'}[mode]
    record('=== '+label+' | Commander '+VERSION+' ===','maintenance.log',True)
    try:
        code=capture([sys.executable,'-u',SCRIPT,'--worker',mode,value])
    except BaseException as exc:
        record(label+' interrupted: '+type(exc).__name__,'maintenance.log')
        raise
    record(label+' finished, exit code '+str(code),'maintenance.log')
    if code:print('Operation failed. Open Logs > View logs in Commander.')

def report(gs,ps,latest,selected=None,include=False):
    lines=['Kindi Commander '+VERSION+' | '+time.strftime('%Y-%m-%d %H:%M:%S %Z'),
           'Kernel '+platform.release()+' | Latest release '+str(latest or 'unavailable')]
    for g in gs:
        lines.append("GPU {index} {name} | {driver} | {used}/{total} MiB".format(**g))
    for p in ps:
        lines.append(f"{p['name']} | {p['image']} | {p['state']} | port {p['port']} | {context_caption(p)} | GPU {str(p['gpu'])[:12]}")
    lines+=['','Commander events',history('commander.log',30),'','Installation and upgrade output',history('maintenance.log',180)]
    if include and selected:
        lines+=['','Docker logs for '+selected['name']]
        try:
            r=sp.run(['docker','logs','--timestamps','--tail','80',selected['id']],stdout=sp.PIPE,stderr=sp.STDOUT,text=True,errors='replace',timeout=8)
            lines.extend(r.stdout.splitlines())
        except Exception as e:lines.append(str(e))
    return '\n'.join(clean(line) for line in lines)[-26000:]

def copy_text(root,content):
    root.clipboard_clear()
    root.clipboard_append(content)

def run(*args,timeout=12):
    p=sp.run(args,capture_output=True,text=True,errors='replace',timeout=timeout)
    if p.returncode:raise RuntimeError(p.stderr.strip()[:600] or 'Command failed: '+args[0])
    return p.stdout.strip()

def cards():
    data=run('nvidia-smi','--query-gpu=index,uuid,name,memory.used,memory.total,utilization.gpu,temperature.gpu,memory.free','--format=csv,noheader,nounits')
    return [dict(index=i,id=u,name=n,used=int(a) if a.isdigit() else None,total=int(b) if b.isdigit() else None,load=c,temp=t,free=int(f) if f.isdigit() else None)
            for i,u,n,a,b,c,t,f in csv.reader(data.splitlines(),skipinitialspace=True)]

def parse(d):
    cfg,h=d['Config'],d['HostConfig']
    name=d['Name'].lstrip('/')
    if name.startswith('kc-backup-'):return
    if name.endswith('-route') and (cfg.get('Cmd') or [''])[0]=='route' and not h.get('DeviceRequests'):return
    env=dict(x.split('=',1) for x in cfg.get('Env') or [] if '=' in x)
    gpu=(cfg.get('Labels') or {}).get(LABEL)
    image=cfg['Image']
    if not (gpu or re.search(r'(^|/)kindi([:@/-]|$)',image) or (name.startswith('kindi') and any(k.startswith('KINDI_') for k in env))):return
    devices=[i for r in h.get('DeviceRequests') or [] for i in r.get('DeviceIDs') or []]
    b=next((b for k,bs in sorted((h.get('PortBindings') or {}).items(),key=lambda x:x[0]!='8093/tcp')
            for b in bs or [] if b.get('HostPort')), {})
    path=next((m['Source'] for m in d.get('Mounts',[]) if m['Destination']=='/data'),'')
    labels=cfg.get('Labels') or {}
    return dict(id=d['Id'],policy=(h.get('RestartPolicy') or {}).get('Name') or 'no',
        pci_order=not devices and env.get('CUDA_DEVICE_ORDER')=='PCI_BUS_ID',host_ids=bool(devices),image_id=d.get('Image'),label_version=labels.get('org.opencontainers.image.version'),
        compose=bool(labels.get('com.docker.compose.project')),name=name,model=env.get('KINDI_MODEL_NAME') or env.get('KINDI_MODEL',image),ctx=env.get('KINDI_CTX','auto'),
        gpu=gpu or ','.join(devices) or env.get('CUDA_VISIBLE_DEVICES','all / unknown'),
        port=b.get('HostPort',''),bind=b.get('HostIp',''),path=path,managed=bool(gpu),state=d['State']['Status'],image=image)

def local():
    context=json.loads(run('docker','context','inspect'))[0]
    host=context['Endpoints']['docker']['Host']
    if not host.startswith('unix://') or not os.getenv('DOCKER_HOST',host).startswith('unix://'):
        raise ValueError('Select a local Unix socket Docker context first.')

def instances():
    local()
    ids=run('docker','ps','-aq','--no-trunc').split()
    if not ids:return []
    ps=[p for d in json.loads(run('docker','inspect','--type','container',*ids)) if (p:=parse(d))]
    resolve_cards(ps)
    return ps

def ready(p):
    con=http.client.HTTPConnection('127.0.0.1',int(p['port']),timeout=.65)
    try:
        con.request('GET','/health')
        r=con.getresponse()
        data=json.loads(r.read(65536))
        if r.status==200 and data.get('ok') is True:
            p['version']=str(data.get('kindi',''))
            p['actual']=str(data.get('ctx',''))
            return True
    except Exception:pass
    finally:con.close()
    return False

INSTANCE_SLUG=r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}'
INSTANCE_NAME='kindi-'+INSTANCE_SLUG

def check_instance_name(name):
    if not re.fullmatch(INSTANCE_SLUG,name):
        raise ValueError('Use 1-40 characters (A-Z, a-z, 0-9, hyphens or underscores). Start with a letter or digit.')

def check(p,gs,ps,live=True):
    check_instance_name(p['slug'])
    if (p['model'] not in MODELS and p['model'] not in BUNDLED) or p['gpu'] not in [g['id'] for g in gs]:raise ValueError('Select an available NVIDIA GPU and model.')
    if not 1024<=int(p['port'])<=65535 or not 512<=int(p['ctx'])<=262144:raise ValueError('Use port 1024–65535 and context 512–262144.')
    if p['bind'] not in ('127.0.0.1','0.0.0.0'):raise ValueError('Invalid bind address.')
    folder=Path(p['base']).expanduser()
    if live and (not folder.is_absolute() or any(c in str(folder) for c in ',:\n"')):raise ValueError('Choose an absolute directory without commas, quotes or colons.')
    path=folder/p['slug']
    if live and (path.exists() or path.is_symlink()):raise ValueError(f'Folder already exists. Choose a new name.\n{path}')
    if any(x['name']=='kindi-'+p['slug'] or x['port']==str(int(p['port'])) for x in ps):raise ValueError('Name or port already assigned. Choose another.')
    if live:
        with socket.socket() as s:s.bind((p['bind'],int(p['port'])))
    return path

def command(p,path,user):
    return ['docker','create','--name','kindi-'+p['slug'],'--label',LABEL+'='+p['gpu'],'--restart',p.get('policy','unless-stopped'),
            '--gpus','device='+p['gpu'],'--user',user,'-p',f"{p['bind']}:{int(p['port'])}:8093",
            '--mount',f'type=bind,src={path},dst=/data','-e','KINDI_MODEL='+p['model'],'-e','KINDI_CTX='+str(int(p['ctx']))]+(
            ['-e','KINDI_API_KEY'] if p['bind']=='0.0.0.0' else [])+[IMAGE]

POLICIES={'unless-stopped':'Remember previous state','no':'Manual start only','always':'Always start on boot'}
ACTIVE=('running','paused','restarting')

def policy(p):
    return p.get('policy','no')

def resolve_cards(ps):
    # Original installer selects CUDA ordinals in PCI order. Docker device
    # requests use the host index or UUID. Never equate the two blindly.
    if not any(str(p['gpu']).replace(',','').isdigit() for p in ps):return
    try:
        rows=list(csv.reader(run('nvidia-smi','--query-gpu=index,uuid,pci.bus_id','--format=csv,noheader').splitlines(),skipinitialspace=True))
        host={i:u for i,u,b in rows}
        pci={str(i):row[1] for i,row in enumerate(sorted(rows,key=lambda r:r[2].lower()))}
    except Exception:return
    for p in ps:
        mapping=pci if p.get('pci_order') else host if p.get('host_ids') else {}
        p['physical']=','.join(mapping.get(i,i) for i in p['gpu'].split(','))

def overlap(a,b):
    def ids(x):
        parts=set(x.get('physical',x['gpu']).split(','))
        return parts if all(i.startswith('GPU-') for i in parts) else set()
    left,right=ids(a),ids(b)
    return not left or not right or bool(left & right)

def conflict(p,ps):
    return [x['name'] for x in ps if x['id']!=p.get('id') and x['state'] in ACTIVE and overlap(p,x)]

def guard(p,ps,starting=False):
    mode=policy(p)
    if mode not in POLICIES:raise ValueError('Unsupported restart policy.')
    if starting:
        busy=conflict(p,ps)
        if busy:raise ValueError('Stop the instance using this GPU first, or verify unknown GPU assignments: '+', '.join(busy))
    if mode=='no':return
    for other in ps:
        if other['id']==p.get('id') or policy(other)=='no' or not overlap(p,other):continue
        if mode=='always' or policy(other)!='unless-stopped' or (
            (starting or p.get('state') in ACTIVE) and other['state'] in ACTIVE):
            raise ValueError('Startup conflict with '+other['name']+'. Use Manual start only for the other instance or use Remember previous state for both. Only one can run per GPU.')

def set_policy(cid,mode):
    if mode not in POLICIES:raise ValueError('Unsupported policy.')
    run('docker','update','--restart='+mode,cid)

def current_instance(p):
    ps=instances()
    current=next((x for x in ps if x['id']==p['id'] and x['name']==p['name']),None)
    if not current or current['state']!=p['state'] or policy(current)!=policy(p):
        raise ValueError('Instance changed. Refresh and reopen Details.')
    return current,ps

def save_policy(p,mode):
    with operation_lock():
        current,ps=current_instance(p)
        if current['compose'] or not (current['managed'] or current['name']=='kindi'):
            raise ValueError('Use the original deployment tool.')
        guard(dict(current,policy=mode),ps)
        set_policy(current['id'],mode)
        if policy(inspect_server(current['id'])[1])!=mode:raise ValueError('Docker did not confirm the restart policy.')
        record('Startup for '+current['name']+' set to '+mode)

def startup_box(w,current):
    val=tk.StringVar(w,POLICIES.get(current,'Select a policy'))
    box=ttk.Combobox(w,values=list(POLICIES.values()),state='readonly',textvariable=val,width=26)
    return box,lambda:next(k for k,v in POLICIES.items() if v==val.get())

def startup_controls(app,w,p):
    row=panel(w);row.pack(anchor='w',pady=4)
    label(row,'Startup  ',10,INK,True).pack(side='left')
    box,read=startup_box(row,policy(p))
    box.pack(side='left')
    def save():
        if box.current()<0:return
        mode=read()
        if mode=='always' and not messagebox.askokcancel('Always start on boot','Docker may start this instance after a reboot even if you stopped it. Other instances on this GPU must be manual.',parent=w):return
        button.config(state='disabled')
        def done(error):
            button.config(state='normal')
            if isinstance(error,Exception):messagebox.showerror('Startup unchanged or unconfirmed',str(error),parent=w)
            else:
                w.destroy()
                app.refresh()
        background(w,lambda:save_policy(p,mode),done)
    button=btn(row,'Save startup',save,TEAL,WHITE)
    button.pack(side='left',padx=6)


def install(p):
    p.setdefault('policy','unless-stopped')
    existing=instances()
    guard(p,existing)
    if not valid_id(p['model']):raise ValueError('Invalid model ID.')
    if p['model'] not in MODELS:MODELS.append(p['model'])
    check(p,cards(),existing)
    print('Preparing',p['model'],'on',p['gpu'],'\nImage:',IMAGE,flush=True)
    opts=run('docker','info','--format','{{json .SecurityOptions}}')
    user='0:0' if 'rootless' in opts else f'{os.getuid()}:{os.getgid()}'
    sp.run(['docker','pull',IMAGE],check=True)
    verify_catalog(p['model'])
    key=generate_key() if p['bind']==LAN else ''
    ps=instances()
    guard(p,ps)
    path=check(p,cards(),ps)
    path.mkdir(mode=0o700,parents=True)
    mark_folder(path)
    print('Data folder:',path,flush=True)
    cid=create_checked(p,path,user,key)
    if p.get('bridge'):
        try:install_bridge(dict(p,name='kindi-'+p['slug']))
        except Exception:
            print('Container created and left stopped. Retry Bridge in Details. Do not create the instance again.')
            raise
    if not p['start'] or conflict(p,instances()):
        print('Created stopped. Start in Commander to download and prepare the model.')
        return
    guard(dict(p,id=cid),instances(),True)
    run('docker','start',cid,timeout=90)
    print('First startup can take several minutes. Closing this log view leaves Docker running.',flush=True)
    logs=sp.Popen(['docker','logs','-f','--tail','50',cid])
    try:
        while logs.poll() is None:
            if ready(p):
                print('\nReady at http://127.0.0.1:'+p['port']+'/v1')
                return
            time.sleep(2)
        print('Log stream ended. Check instance status in Commander.')
    finally:
        if logs.poll() is None:logs.terminate()

def terminal(*args):
    exe=shutil.which('gnome-terminal') or shutil.which('x-terminal-emulator')
    if not exe:raise RuntimeError('Install gnome-terminal or xterm.')
    sp.Popen([exe,'--' if exe.endswith('gnome-terminal') else '-e',sys.executable,SCRIPT,*args])

def fetch_script(url,path):
    result=sp.run(['curl','-q','-fsSL','--proto','=https','--proto-redir','=https',
                   '--connect-timeout','10','--max-time','40','--max-filesize','4194304',
                   '--output',str(path),'--write-out','%{http_code}',url],
                  capture_output=True,text=True,timeout=45)
    if result.returncode or result.stdout.strip()!='200':
        raise RuntimeError(f'HTTP {result.stdout.strip() or "unknown"}, curl exit {result.returncode}: '+result.stderr.strip()[:200])
    data=path.read_bytes()
    if not data.startswith(b'#!') or b'--dry-run' not in data or b'kindi' not in data.lower() or b'\0' in data:
        raise ValueError('Unexpected content. Expected a Kindi installer supporting --dry-run.')
    if sp.run(['bash','-n',str(path)],capture_output=True,timeout=10).returncode:
        raise ValueError('Installer failed the Bash syntax check.')

def download_installer(path):
    print('Downloading from amirhusain.com with curl…',flush=True)
    try:
        fetch_script('https://amirhusain.com/kindi/install.sh',path)
        print('Downloaded official installer from amirhusain.com.')
        return
    except (OSError,RuntimeError,ValueError,sp.TimeoutExpired) as exc:
        print('Primary download failed:',exc,flush=True)
    path.unlink(missing_ok=True)
    print('Checking the latest stable ahtx/kindi release on GitHub…',flush=True)
    try:
        tag=latest_release(raw=True)
        if not re.fullmatch(r'[a-zA-Z0-9._-]+',tag) or not version_key(tag):
            raise ValueError('Unexpected release tag.')
        print('Downloading install.sh from GitHub release '+tag,flush=True)
        fetch_script('https://raw.githubusercontent.com/ahtx/kindi/'+tag+'/install.sh',path)
    except Exception as exc:
        raise RuntimeError('GitHub fallback failed. No installer was run. '+str(exc)) from exc

def saved_key(root):
    path=root/'api-key'
    if path.is_symlink() or not path.is_file():return ''
    value=path.read_text().rstrip('\r\n')
    if value.lower()=='none' or not value.strip() or '\n' in value:return ''
    return value

def auth_check(args,p):
    files=[]; direct=[]
    for i,arg in enumerate(args):
        if arg in ('--env-file','--env','-e'):
            if i+1>=len(args):return False
            (files if arg=='--env-file' else direct).append(args[i+1])
        elif arg.startswith('--env-file='):files.append(arg.partition('=')[2])
        elif arg.startswith('--env='):direct.append(arg.partition('=')[2])
        elif arg.startswith('-e') and len(arg)>2:direct.append(arg[2:].removeprefix('='))
    direct=[v for v in direct if v.partition('=')[0]=='KINDI_API_KEY']
    root=Path(p['path'])
    key=saved_key(root)
    if not key or not p['key_ok']:return False
    if files:
        target=root/'api-key.env'
        if files!=[str(target)] or direct or target.is_symlink() or not target.is_file():return False
        entries=[x for x in target.read_text().splitlines() if x.strip() and not x.lstrip().startswith('#')]
        return entries==['KINDI_API_KEY='+key]
    return direct==['KINDI_API_KEY='+key]

def check_replacement(p,prior):
    after=original_profile()
    if any(after[k]!=p[k] for k in ('model','gpu','ctx','bind','port','path')):
        raise RuntimeError('Installer finished but server settings changed. Check Docker before resuming traffic.')
    if p['bind']=='0.0.0.0':
        if not prior or not after['key_ok'] or saved_key(Path(p['path']))!=prior:
            raise RuntimeError('Installer finished but LAN key continuity failed. Check the server before resuming traffic.')
        print('LAN key unchanged in saved file and replacement container.')
    print('Server settings verified. Test a request from your client.')

def original_profile():
    local()
    d=json.loads(run('docker','inspect','--type','container','kindi'))[0]
    p=parse(d)
    if not p or p['managed'] or p['compose'] or not re.fullmatch(r'kindi:v?[\d.]+',p['image']):
        raise ValueError('Expected the original install.sh container named kindi.')
    env=dict(x.split('=',1) for x in d['Config'].get('Env',[]) if '=' in x)
    root=Path.home()/'.kindi'
    if not p['path'] or Path(p['path']).resolve()!=root.resolve() or not (root/'install.json').is_file():
        raise ValueError('Cannot verify original ~/.kindi installation. No changes made.')
    if any(re.fullmatch(r'kindi-\d+',x) for x in run('docker','ps','-a','--format','{{.Names}}').splitlines()):
        raise ValueError('Additional original servers detected. Single-server update stopped.')
    model=re.fullmatch(r'bonsai2-([249]b)',p['model'])
    if not model or env.get('KINDI_PACK')!='/data/pack-'+model[1] or env.get('KINDI_HEAD')!='exact':
        raise ValueError('Expected an original Bonsai 2B, 4B or 9B pack with exact head.')
    if not re.fullmatch(r'\d+',p['gpu']) or not p['ctx'].isdigit() or not p['port'].isdigit():
        raise ValueError('Cannot identify one GPU, context and port.')
    if p['bind'] not in ('0.0.0.0','127.0.0.1') or len(d['HostConfig']['PortBindings'].get('8093/tcp') or [])!=1:
        raise ValueError('Unsupported port mapping.')
    stored=saved_key(root)
    key=env.get('KINDI_API_KEY','')
    return dict(id=p['id'],model=p['model'],size=model[1],gpu=p['gpu'],ctx=p['ctx'],port=p['port'],
                bind=p['bind'],path=str(root),key_ok=bool(stored and key and stored==key),
                key_present=bool(key),image=p['image'],policy=policy(p))

def config_args(menu,p):
    matches=re.findall(r'^\s*(\d+)\)\s+Ternary-Bonsai-2\s+'+p['size']+r'\s+on GPU '+p['gpu']+r'\s*\(',menu,re.M|re.I)
    if len(matches)!=1:raise ValueError('No unique single-GPU choice for this model. Check installer menu.')
    return ['--config',matches[0],'--ctx',p['ctx'],'--port',p['port']]+(['--lan'] if p['bind']=='0.0.0.0' else [])

def verify_plan(plan,p):
    import shlex
    servers=re.findall(r'^\s*ok\s+server \d+:.*$',plan,re.M)
    launches=re.findall(r'^\s*\$\s+(docker run .*?--name\s+.*)$',plan,re.M)
    if len(servers)!=1 or len(launches)!=1:
        raise ValueError('Expected exactly one server and one Docker launch.')
    args=shlex.split(launches[0])
    def values(flag):
        return [args[i+1] for i,a in enumerate(args[:-1]) if a==flag]
    pub=p['bind']+':'+p['port']+':8093'
    allowed=[pub]
    if p['bind']=='0.0.0.0':allowed.append(p['port']+':8093')
    if values('--name')!=['kindi'] or values('-p') not in [[x] for x in allowed]:
        raise ValueError('Unexpected container name, port or LAN binding.')
    if p['path']+':/data' not in values('-v'):raise ValueError('Data folder changed.')
    expected={'KINDI_MODEL_NAME':p['model'],'KINDI_PACK':'/data/pack-'+p['size'],'KINDI_CTX':p['ctx'],
              'CUDA_VISIBLE_DEVICES':p['gpu'],'KINDI_HEAD':'exact','KINDI_HOST':'0.0.0.0'}
    for name,val in expected.items():
        if [x for x in values('-e') if x.startswith(name+'=')]!=[name+'='+val]:
            raise ValueError('Plan mismatch for '+name)
    if any(shlex.split(line) not in (['docker','stop','kindi'],['docker','rm','-f','kindi'],['docker','rm','kindi'])
           for line in re.findall(r'^\s*\$\s+(docker (?:stop|rm) .*)$',plan,re.M)):
        raise ValueError('Unexpected container stop or removal.')
    return auth_check(args,p) if p['bind']=='0.0.0.0' else False

def preview(path,args):
    result=sp.run(['bash',str(path),*args,'--dry-run'],cwd=path.parent,stdout=sp.PIPE,
                  stderr=sp.STDOUT,text=True,errors='replace',timeout=240)
    text=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',result.stdout)
    if result.returncode:
        for line in text.splitlines()[-25:]:print(clean(line))
        raise RuntimeError('Dry run failed with exit code '+str(result.returncode))
    return text

import hashlib,tarfile,uuid,stat
GIB=1024**3
RESERVE=10*GIB
KEEP=2
BACKUPS=Path.home()/'.local/share/kindi-commander/backups'
PARTS=('container.json','image.tar','data.tar')

from contextlib import contextmanager
DEFAULT_ROOT=BACKUPS
PREFS=Path.home()/'.config/kindi-commander/backups.json'
STATE_DIR=Path.home()/'.local/share/kindi-commander'
CLEANUP=True
REUSE=True
ACTIVE_MOUNT=None
NETWORK_TYPES={'nfs','nfs4','cifs','smb3','smbfs','fuse.sshfs','fuse.gvfsd-fuse','fuse.rclone','davfs','fuse.davfs','fuse.smbnetfs','ceph'}

@contextmanager
def operation_lock():
    import fcntl
    STATE_DIR.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (STATE_DIR/'operation.lock').open('a') as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('A backup or update is running. Wait for it to finish.')
        yield

def preferences():
    defaults=dict(root=str(DEFAULT_ROOT),locations={str(DEFAULT_ROOT):None},keep=2,reserve=10,cleanup=True,reuse=True)
    if not PREFS.exists():return defaults
    obj=json.loads(PREFS.read_text())
    if (not isinstance(obj,dict) or not isinstance(obj.get('locations'),dict)
        or obj.get('root') not in obj['locations'] or type(obj.get('keep'))!=int or not 1<=obj['keep']<=100
        or type(obj.get('reserve'))!=int or not 0<=obj['reserve']<=1000000
        or any(type(obj.get(k))!=bool for k in ['cleanup','reuse'])):
        raise ValueError('Invalid backup preferences. Check '+str(PREFS))
    obj['locations'][str(DEFAULT_ROOT)]=None
    return obj

def save_preferences(obj):
    PREFS.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tempfile.NamedTemporaryFile('w',dir=PREFS.parent,delete=False) as f:
        json.dump(obj,f,indent=2)
        f.flush();os.fsync(f.fileno())
    os.replace(f.name,PREFS)

def configure():
    global BACKUPS,RESERVE,KEEP,CLEANUP,REUSE,ACTIVE_MOUNT
    obj=preferences()
    BACKUPS=Path(obj['root'])
    ACTIVE_MOUNT=obj['locations'][obj['root']]
    KEEP=obj['keep'];RESERVE=obj['reserve']*GIB
    CLEANUP=obj['cleanup'];REUSE=obj['reuse']

def mount_info(path):
    fields=run('findmnt','-n','-T',str(path),'-o','FSTYPE,SOURCE,TARGET','--raw')
    fs=fields.split()[0]
    return dict(fs=fs,identity=hashlib.sha256(fields.encode()).hexdigest())

def require_root(root,identity):
    if not root.is_absolute() or root==Path('/') or root.resolve()!=root:
        raise ValueError('Use a dedicated absolute folder without symbolic links.')
    if identity is None and root==DEFAULT_ROOT:return
    if not identity or not root.is_dir() or mount_info(root)!=identity:
        raise OSError('Backup location unavailable or mount changed. Reconnect the original share or choose another folder.')

def location_test(raw,network):
    root=Path(raw.strip()).expanduser()
    if not root.is_absolute() or raw.strip().startswith('//'):
        raise ValueError('Choose a mounted Ubuntu folder such as /mnt/nas/Kindi. Network URLs are not paths.')
    if root==DEFAULT_ROOT and network:
        raise ValueError('Choose the private folder on the mounted share rather than the built-in local path.')
    if root==DEFAULT_ROOT and not network:
        require_root(root,None)
        base=next(p for p in [root,*root.parents] if p.is_dir())
        identity=None
    else:
        if not root.is_dir():raise ValueError('Select an existing directory on the mounted drive.')
        if root==Path.home() or root==Path('/') or (root/'manifest.json').exists() or root.is_relative_to(Path.home()/'.kindi'):
            raise ValueError('Choose a dedicated backup folder outside Kindi data.')
        identity=mount_info(root)
        require_root(root,identity)
        if network and identity['fs'] not in NETWORK_TYPES:
            raise ValueError('No mounted SMB, NFS or supported network filesystem detected at this path.')
        base=root
    with tempfile.TemporaryDirectory(prefix='.kc-probe-',dir=base) as tmp:
        folder=Path(tmp)/'write';folder.mkdir(mode=0o700)
        probe=folder/'sample'
        with probe.open('xb') as f:
            f.write(b'Commander storage test');f.flush();os.fsync(f.fileno())
        probe.chmod(0o600)
        target=folder.with_name('committed')
        folder.rename(target)
        if (target/'sample').read_bytes()!=b'Commander storage test':raise OSError('Read-back failed.')
        try:os.link(target/'sample',target/'second');links=True
        except OSError:links=False
    return root,identity,links,shutil.disk_usage(base).free

def store_settings(raw,network,keep,reserve,cleanup,reuse):
    keep=int(keep);reserve=int(reserve)
    if not 1<=keep<=100 or not 0<=reserve<=1000000:raise ValueError('Keep 1–100 copies and reserve 0–1,000,000 GiB.')
    with operation_lock():
        result=location_test(raw,network)
        root,identity,links,free=result
        if free<=reserve*GIB:raise ValueError('Free space does not exceed the selected reserve.')
        obj=preferences()
        obj['locations'][str(root)]=identity
        obj.update(root=str(root),keep=keep,reserve=reserve,cleanup=cleanup,reuse=reuse)
        save_preferences(obj)
        return result

def protected(path):
    return (path/'KEEP').exists() or (path/'KEEP').is_symlink()

def eligible(pairs):
    return [(d,m) for d,m in pairs if not protected(d)]

def history_rows(root):
    obj=preferences()
    require_root(root,obj['locations'][str(root)])
    rows=[]
    if root.is_dir():
        for folder in root.iterdir():
            if folder.is_symlink() or not folder.is_dir():continue
            for path,m in snapshots(folder):
                rows.append((path,m,protected(path)))
    base=next(p for p in [root,*root.parents] if p.is_dir())
    return sorted(rows,key=lambda row:row[1]['created'],reverse=True),shutil.disk_usage(base).free

def ensure_selection(path,m):
    root=path.parent.parent
    require_root(root,preferences()['locations'][str(root)])
    if path.resolve()!=path or metadata(path)!=m:
        raise ValueError('Backup changed or unavailable. Refresh the list.')

def remove_files(path,m):
    if path.resolve()!=path or metadata(path)!=m or protected(path):
        raise ValueError('Protected or changed backup. Refresh the list.')
    for item in (*PARTS,'manifest.json'):(path/item).unlink()
    path.rmdir()

def manage_snapshot(action,path,m,target=None):
    with operation_lock():
        ensure_selection(path,m)
        if action=='Verify':
            verify_snapshot(path)
            return 'All three SHA-256 checks passed for '+path.name
        if action=='Protect':
            (path/'KEEP').touch(mode=0o600,exist_ok=False)
            return 'Protected from cleanup and deletion.'
        if action=='Unprotect':
            if (path/'KEEP').is_symlink():raise ValueError('Invalid protection marker.')
            (path/'KEEP').unlink()
            return 'Protection removed.'
        if action=='Delete':
            remove_files(path,m)
            return 'Deleted '+path.name
        if action!='Copy':raise ValueError('Invalid backup action.')
        obj=preferences()
        dest=Path(target)
        identity=obj['locations'][str(dest)]
        require_root(dest,identity)
        if dest==path.parent.parent or dest.is_relative_to(path):raise ValueError('Choose a different destination.')
        parent=dest/path.parent.name
        if parent.resolve()!=parent:raise ValueError('Destination cannot be a symbolic link.')
        parent.mkdir(mode=0o700,parents=dest==DEFAULT_ROOT,exist_ok=True)
        final=parent/path.name
        if final.exists() or final.is_symlink():raise FileExistsError('This backup already exists there.')
        reserve=obj['reserve']*GIB
        if shutil.disk_usage(parent).free<sum(m['sizes'].values())+reserve+1024**2:
            raise OSError('Insufficient free space at destination.')
        tmp=Path(tempfile.mkdtemp(prefix='.pending-',dir=parent))
        try:
            for name in PARTS:
                with (path/name).open('rb') as src,(tmp/name).open('xb') as out:
                    while chunk:=src.read(4*1024**2):
                        if shutil.disk_usage(tmp).free<reserve+len(chunk):raise OSError('Destination reserve reached.')
                        out.write(chunk)
                    out.flush();os.fsync(out.fileno())
                (tmp/name).chmod(0o600)
                if checksum(tmp/name)!=m['sha256'][name]:raise ValueError('Copy verification failed.')
            (tmp/'manifest.json').write_text(json.dumps(m,indent=2))
            if protected(path):(tmp/'KEEP').touch(mode=0o600)
            ensure_selection(path,m);require_root(dest,identity)
            if final.exists() or final.is_symlink():raise FileExistsError('Destination is no longer empty.')
            tmp.rename(final)
            if metadata(final)!=m:raise ValueError('Destination manifest is invalid.')
            return 'Verified copy saved to '+str(final)
        finally:
            if tmp.exists():shutil.rmtree(tmp)

def gib(n):
    return f'{n/GIB:.2f} GiB'

def checksum(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(2**20),b''):h.update(block)
    return h.hexdigest()

def metadata(path):
    if path.is_symlink() or not path.is_dir() or not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{12}',path.name):return
    try:
        if {x.name for x in path.iterdir()}-{'KEEP'}!=set(PARTS)|{'manifest.json'}:return
        if any(x.is_symlink() or not x.is_file() for x in path.iterdir()):return
        m=json.loads((path/'manifest.json').read_text())
        if (m['format']=='kindi-commander-v1' and m['instance']==path.parent.name and m['folder']==path.name
            and isinstance(m['created'],int) and 0<m['created']<2**63 and isinstance(m['image'],str)
            and all((path/k).stat().st_size==m['sizes'][k] and re.fullmatch('[0-9a-f]{64}',m['sha256'][k]) for k in PARTS)):
            return m
    except (OSError,KeyError,ValueError,TypeError):return

def snapshots(root):
    if not root.is_dir() or root.is_symlink():return []
    return sorted([(x,m) for x in root.iterdir() if (m:=metadata(x))],key=lambda pair:pair[1]['created'],reverse=True)

def verify_snapshot(path):
    m=metadata(path)
    if not m or any(checksum(path/k)!=m['sha256'][k] for k in PARTS):
        raise ValueError('Backup verification failed for '+path.name)

def rotate(path):
    try:
        if not CLEANUP:return
        require_root(BACKUPS,ACTIVE_MOUNT)
        root=path.parent
        if root.parent!=BACKUPS or root.resolve()!=root or not metadata(path):raise ValueError('Unexpected backup location.')
        ordered=eligible(snapshots(root))
        if not ordered or ordered[0][0]!=path:raise ValueError('Unexpected backup order.')
        if len(ordered)<=KEEP:return
        # The current backup was just verified. Check the other restore point too.
        if KEEP>1:verify_snapshot(ordered[1][0])
        for old,m in ordered[KEEP:]:
            if metadata(old)!=m or old.resolve()!=old:continue
            require_root(BACKUPS,ACTIVE_MOUNT)
            remove_files(old,m)
            print('Retired older Commander backup',old.name,flush=True)
    except Exception as exc:
        print('Backup cleanup incomplete:',exc)

def data_bytes(source):
    def fail(error):raise error
    total=0
    for base,dirs,files in os.walk(source,onerror=fail):
        for name in dirs+files:
            file=Path(base)/name
            st=file.lstat()
            total+=2048
            if stat.S_ISREG(st.st_mode):
                if not os.access(file,os.R_OK):raise PermissionError('Unreadable data file: '+name)
                total+=st.st_size
    return total

def backup_info(cid):
    d=json.loads(run('docker','inspect','--type','container',cid))[0]
    p=parse(d)
    if not p or p['id']!=cid or not (p['managed'] or p['name']=='kindi'):
        raise ValueError('Instance identity changed. Refresh and retry.')
    if p['state'] not in ('running','created','exited'):raise ValueError('Unexpected container state.')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',p['name']):raise ValueError('Invalid backup name.')
    if not p['path'] or not Path(p['path']).is_dir():raise ValueError('Missing /data directory.')
    source=Path(p['path']).resolve()
    root=BACKUPS/p['name']
    if root.resolve()!=root or source==BACKUPS or source in root.parents or BACKUPS in source.parents:
        raise ValueError('Backup location overlaps data or uses a symbolic link.')
    require_root(BACKUPS,ACTIVE_MOUNT)
    return d,p,source,root

def backup_plan(cid):
    d,p,source,root=backup_info(cid)
    print('\nBackup check for',p['name'],flush=True)
    print('Source:',source,'\nDestination:',root)
    # Exercise a real private write/read cycle without creating a restore point.
    parent=next(x for x in (root,*root.parents) if x.is_dir())
    with tempfile.TemporaryDirectory(dir=parent,prefix='.kc-check-') as tmp:
        sample=Path(tmp)/'probe'
        sample.write_bytes(b'Kindi Commander')
        if sample.read_bytes()!=b'Kindi Commander':raise OSError('Backup storage test failed.')
        links=False
        if REUSE:
            try:os.link(sample,Path(tmp)/'probe-link');links=True
            except OSError:print('Hard links unavailable. Budgeting for a separate image.')
    if not shutil.which('tar'):raise RuntimeError('GNU tar is required.')
    size=data_bytes(source)
    image=int(run('docker','image','inspect','--format','{{.Size}}',d['Image']))
    free=shutil.disk_usage(parent).free
    existing=snapshots(root)
    reuse=next(((x,m) for x,m in existing if m['image']==d['Image']),None) if links else None
    if reuse:print('Checking saved image for reuse…',flush=True)
    if reuse and checksum(reuse[0]/'image.tar')!=reuse[1]['sha256']['image.tar']:reuse=None
    required=int((size+(0 if reuse else image))*1.10)+64*1024**2
    print('Storage probe passed. Data',gib(size),'| Docker image',gib(image),'| reuse saved image:',bool(reuse))
    print('Estimated new space with margin',gib(required),'| free',gib(free),'| reserve',gib(RESERVE))
    print('Keep '+str(KEEP)+' standard backups per instance.' if CLEANUP else 'Cleanup disabled.', 'Found',len(existing),'including',len(existing)-len(eligible(existing)),'protected.')
    print('Retire after success:',', '.join(x.name for x,m in eligible(existing)[KEEP-1:] if CLEANUP) or 'none')
    if free<required+RESERVE:raise OSError('Insufficient free space for backup and reserve. No older backups removed.')
    print('Backup preflight passed. No container stopped or backup created by this check.',flush=True)
    return d,p,source,root,reuse

def stream_archive(cmd,target):
    with target.open('xb') as f,sp.Popen(cmd,stdout=sp.PIPE,stderr=sp.DEVNULL) as proc:
        try:
            while True:
                block=proc.stdout.read(4*1024**2)
                if not block:break
                if shutil.disk_usage(target.parent).free<len(block)+RESERVE:
                    raise OSError('Disk reserve reached. Stopping backup.')
                f.write(block)
            if proc.wait():raise RuntimeError(cmd[0]+' archive failed. Check access, disk space and file changes.')
            f.flush();os.fsync(f.fileno())
        except BaseException:
            if proc.poll() is None:proc.kill()
            raise

def create_backup(cid,keep_stopped=False):
    d,p,source,root,reuse=backup_plan(cid)
    require_root(BACKUPS,ACTIVE_MOUNT)
    if BACKUPS==DEFAULT_ROOT:BACKUPS.mkdir(mode=0o700,parents=True,exist_ok=True)
    root.mkdir(mode=0o700,parents=ACTIVE_MOUNT is None,exist_ok=True)
    name=time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:12]
    tmp=Path(tempfile.mkdtemp(dir=root,prefix='.pending-'))
    final=root/name
    restart=False
    try:
        (tmp/'container.json').write_text(json.dumps([d],indent=2))
        print('Saving Docker image by immutable ID…',flush=True)
        if reuse:
            try:os.link(reuse[0]/'image.tar',tmp/'image.tar')
            except OSError:
                print('Image linking failed. Retrying with a separate image.',flush=True)
                reuse=None
                stream_archive(['docker','image','save',d['Image']],tmp/'image.tar')
        else:stream_archive(['docker','image','save',d['Image']],tmp/'image.tar')
        with tarfile.open(tmp/'image.tar','r|*') as archive:
            if not any(x.name.lstrip('./') in ('manifest.json','index.json') for x in archive):
                raise ValueError('Docker image archive is missing its manifest.')
        if backup_info(cid)[1]!=p:raise RuntimeError('Container changed while preparing backup.')
        if p['state']=='running':
            print('Stopping',p['name'],'for a consistent data copy…',flush=True)
            restart=True
            run('docker','stop',cid,timeout=120)
        if backup_info(cid)[1]['state'] not in ('exited','created'):raise RuntimeError('Container is still running.')
        stream_archive(['tar','--create','--sparse','--file=-','-C',str(source),'.'],tmp/'data.tar')
        print('Comparing archive with source…',flush=True)
        run('tar','--compare','--file',str(tmp/'data.tar'),'-C',str(source),timeout=7200)
        if restart and not keep_stopped:
            run('docker','start',cid,timeout=120)
            restart=False
            print('Original instance restarted.',flush=True)
        print('Verifying backup checksums…',flush=True)
        info=dict(format='kindi-commander-v1',folder=name,instance=p['name'],created=time.time_ns(),
                  image=d['Image'],sizes={k:(tmp/k).stat().st_size for k in PARTS},
                  sha256={k:checksum(tmp/k) for k in PARTS})
        if reuse and info['sha256']['image.tar']!=reuse[1]['sha256']['image.tar']:raise ValueError('Saved image changed.')
        (tmp/'manifest.json').write_text(json.dumps(info,indent=2))
        for item in tmp.iterdir():
            item.chmod(0o600)
            with item.open('rb') as f:os.fsync(f.fileno())
        if json.loads((tmp/'container.json').read_text())[0]['Id']!=cid:raise ValueError('Container record mismatch.')
        if any(checksum(tmp/k)!=info['sha256'][k] for k in PARTS):raise ValueError('Backup checksum mismatch.')
        require_root(BACKUPS,ACTIVE_MOUNT)
        tmp.rename(final)
        if not metadata(final):raise ValueError('Invalid backup manifest.')
        print('Verified backup:',final,flush=True)
        return final
    except BaseException:
        if restart:
            print('Restarting original instance after backup failure.',flush=True)
            run('docker','start',cid,timeout=120)
        raise
    finally:
        if tmp.exists():shutil.rmtree(tmp)

def backup_only(cid):
    local()
    backup_plan(cid)
    if input('Type BACKUP for a real backup with a temporary stop and the configured retention policy: ')!='BACKUP':return
    rotate(create_backup(cid))

# Only the official installer's matching local CUDA build gets this temporary Dockerfile.
def tuned_build(args):
    if not args or args[0]!='build' or '-f' not in args or '-t' not in args:return None
    index=args.index('-f')+1
    tag=args[args.index('-t')+1]
    if not re.fullmatch(r'kindi:\d+\.\d+\.\d+',tag):return None
    src=Path.home()/'.kindi'/('src-'+tag.split(':')[1])
    path=src/'docker/Dockerfile'
    if Path(args[index])!=path or Path(args[-1])!=src:return None
    data=path.read_bytes()
    marker=b'export UV_PYTHON_INSTALL_DIR='
    if data.count(marker)!=1 or b'/tmp/uv pip install' not in data:
        print('Unrecognized Dockerfile. Using publisher download settings.',file=sys.stderr)
        return None
    content=data.replace(marker,b'export UV_HTTP_TIMEOUT=300 UV_HTTP_RETRIES=5 UV_CONCURRENT_DOWNLOADS=2 UV_PYTHON_INSTALL_DIR=',1)
    updated=list(args);updated[index]='-'
    return updated,content

def docker_build_entry(executable,args):
    result=tuned_build(args)
    if result is None:os.execv(executable,[executable,*args])
    command_line,data=result
    print('Commander: uv timeout 300s, 5 retries, 2 concurrent downloads.',file=sys.stderr,flush=True)
    return sp.run([executable,*command_line],input=data).returncode

def installer_environment(folder):
    import shlex
    env=os.environ.copy()
    exe=shutil.which('docker')
    if not exe:return env
    directory=Path(folder)/'build-tools'
    directory.mkdir(mode=0o700)
    shim=directory/'docker'
    shim.write_text('#!/bin/sh\nexec '+shlex.join([sys.executable,'-I',SCRIPT,'--docker-build',str(Path(exe).absolute())])+' "$@"\n')
    shim.chmod(0o700)
    env['PATH']=str(directory)+os.pathsep+env['PATH']
    return env

CTX_LIMIT=262144
CTX_DEFAULT=24576
def tokens(mode,custom):
    if mode=='Default':return str(CTX_DEFAULT)
    if mode=='Maximum':return str(CTX_LIMIT)
    raw=str(custom).strip().replace(',','')
    if mode!='Custom' or not re.fullmatch('[0-9]{1,7}',raw) or not 512<=int(raw)<=CTX_LIMIT:
        raise ValueError('Enter 512 to 262,144 tokens for Bonsai 2.')
    return str(int(raw))

def can_adjust(p):
    return (not p.get('compose') and p['state'] in ('created','running','exited')
            and ((p['managed'] and p['image']==IMAGE and valid_id(p['model']))
                 or (p['name']=='kindi' and re.fullmatch(r'kindi:v?[\d.]+',p['image']) and re.fullmatch('bonsai2-[249]b',p['model']))))

def context_caption(p):
    value=p.get('actual','')
    requested=str(p.get('ctx',''))
    if requested.isdigit():requested=f'{int(requested):,}'
    if not str(value).isdigit():return 'Requested '+requested+'   /   Active unknown'
    return 'Requested '+requested+'   /   Active '+format(int(value),',')

def memory_text(g):
    if not g or not g.get('total') or g.get('used') is None:return 'VRAM unavailable'
    free=g.get('free') if g.get('free') is not None else g['total']-g['used']
    return f"{free:,} MiB free of {g['total']:,} MiB"

def context_controls(parent,initial=None):
    mode=tk.StringVar(parent,'Custom' if initial else 'Default')
    value=tk.StringVar(parent,str(initial or CTX_DEFAULT))
    row=panel(parent)
    mode_box=ttk.Combobox(row,textvariable=mode,values=['Default','Maximum','Custom'],state='readonly',width=13)
    mode_box.pack(side='left')
    field=ttk.Entry(row,textvariable=value,width=14)
    field.pack(side='left',padx=6)
    label(row,'tokens',9,MUTED).pack(side='left')
    last=[str(initial or CTX_DEFAULT)]
    def update(*_):
        if mode.get()=='Custom':
            field.config(state='normal');value.set(last[0])
        else:
            if str(field['state'])=='normal':last[0]=value.get()
            value.set(tokens(mode.get(),''));field.config(state='readonly')
    mode.trace_add('write',update);update()
    return row,lambda:tokens(mode.get(),value.get())

def adjust_dialog(parent,p,gs):
    w=tk.Toplevel(parent,bg=WHITE,padx=18,pady=16);w.title('Adjust context')
    w.transient(parent);w.grab_set()
    g=next((g for g in gs if assigned(g,p)),None)
    label(w,p['name']+'   /   '+p['model'],13,INK,True).pack(anchor='w')
    label(w,(g['name'] if g else p['gpu'])+'   •   '+memory_text(g),10,MUTED).pack(anchor='w',pady=5)
    label(w,context_caption(p),10,TEAL,True).pack(anchor='w')
    row,get=context_controls(w,p['ctx']);row.pack(anchor='w',pady=12)
    label(w,'Maximum requests 262,144 tokens. Kindi may fit a smaller window to available memory. This replaces the container using the same installed image and data. Running requests will be interrupted.',10,MUTED,wraplength=470).pack(anchor='w')
    def submit():
        try:
            value=get()
            if value==p['ctx']:raise ValueError('Choose a different token count.')
            terminal('--context',p['id']+':'+value)
            w.destroy()
        except Exception as exc:messagebox.showerror('Adjust context',str(exc),parent=w)
    btn(w,'Review in terminal',submit,TEAL,WHITE).pack(anchor='e',pady=(15,0))

def context_command(d,p,value,envfile):
    # Recreate the two supported standard Docker layouts. Never put secrets in argv.
    cfg,h=d['Config'],d['HostConfig']
    if not can_adjust(p) or len(d.get('Mounts',[]))!=1 or not p['path'] or not Path(p['path']).is_dir():
        raise ValueError('Only standard Kindi containers with one existing /data mount are supported.')
    if (h.get('Privileged') or h.get('NetworkMode','default') not in ('default','bridge')
        or h.get('Devices') or h.get('CapAdd') or h.get('ExtraHosts') or h.get('PortBindings')!={'8093/tcp':[{'HostIp':p['bind'],'HostPort':p['port']}]}
        or p['bind'] not in ('127.0.0.1','0.0.0.0') or not p['port'] or not d['Mounts'][0].get('RW',True)
        or d['Mounts'][0].get('Type','bind')!='bind' or ':' in p['path']):
        raise ValueError('Custom Docker settings detected. No changes made.')
    policy=(h.get('RestartPolicy') or {}).get('Name') or 'no'
    if policy not in POLICIES:raise ValueError('Unsupported restart policy.')
    if not cfg.get('User'):raise ValueError('Expected an explicit container user.')
    args=['docker','create','--pull=never','--name',p['name'],'--restart',policy,
          '--user',cfg['User'],'-v',p['path']+':/data','-p',p['bind']+':'+p['port']+':8093']
    devices=h.get('DeviceRequests') or []
    if len(devices)!=1:raise ValueError('Expected one NVIDIA device request.')
    gpu=devices[0]
    if gpu.get('Count')==-1:selector='all'
    elif len(gpu.get('DeviceIDs') or [])==1:selector='device='+gpu['DeviceIDs'][0]
    else:raise ValueError('Unsupported GPU assignment.')
    args+=['--gpus',selector]
    if p['managed']:args+=['--label',LABEL+'='+p['gpu']]
    lines=[x for x in cfg.get('Env',[]) if not x.startswith('KINDI_CTX=')]
    if any('\n' in x or '\r' in x for x in lines):raise ValueError('Multiline environment unsupported.')
    with envfile.open('x',encoding='utf8') as f:
        os.fchmod(f.fileno(),0o600)
        f.write('\n'.join(lines+['KINDI_CTX='+tokens('Custom',value)])+'\n')
    return args+['--env-file',str(envfile),p['image'],*(cfg.get('Cmd') or [])]

def adjust_context(spec):
    local()
    cid,value=spec.split(':')
    if not re.fullmatch('[0-9a-f]{64}',cid):raise ValueError('Invalid container ID.')
    value=tokens('Custom',value)
    d=json.loads(run('docker','inspect','--type','container',cid))[0]
    p=parse(d)
    if not p or not can_adjust(p):raise ValueError('Unsupported container.')
    if p['ctx']==value:print('Context already requested.');return
    if not p['managed']:original_profile()
    img=json.loads(run('docker','image','inspect',p['image']))[0]
    if img['Id']!=d['Image'] or d['Config'].get('Entrypoint')!=img['Config'].get('Entrypoint'):
        raise ValueError('The image tag or entrypoint has changed. No changes made.')
    active=p['state']=='running'
    guard(*current_instance(p),starting=active)
    with tempfile.TemporaryDirectory() as folder:
        args=context_command(d,p,value,Path(folder)/'settings.env')
        print('Adjusting',p['name'],p['model'],p['ctx'],'to',value,'tokens. Same image:',p['image'])
        print('Running instance will restart.' if active else 'Instance will remain stopped until you start it.')
        print('Existing model folder:',p['path'])
        if input('Type APPLY to change the context: ')!='APPLY':return
        if run('docker','inspect','--format','{{.State.Status}}',cid)!=p['state']:raise ValueError('State changed. Retry.')
        if run('docker','image','inspect','--format','{{.Id}}',p['image'])!=d['Image']:raise ValueError('Tag changed.')
        parked='kc-backup-context-'+uuid.uuid4().hex[:12]
        renamed=False;new=None
        try:
            if active:run('docker','stop',cid,timeout=120)
            set_policy(cid,'no')
            run('docker','rename',cid,parked);renamed=True
            new=run(*args,timeout=90)
            replacement=json.loads(run('docker','inspect','--type','container',new))[0]
            q=parse(replacement)
            oldenv=set(x for x in d['Config']['Env'] if not x.startswith('KINDI_CTX='))
            if (not q or policy(q)!=policy(p) or replacement['Image']!=d['Image'] or any(q[k]!=p[k] for k in ('name','model','bind','port','gpu','path'))
                or set(replacement['Config']['Env'])!=oldenv|{'KINDI_CTX='+value}):
                raise RuntimeError('Replacement settings did not match.')
            if active:
                run('docker','start',new,timeout=90)
                for _ in range(100):
                    if ready(q):break
                    if run('docker','inspect','--format','{{.State.Running}}',new)!='true':raise RuntimeError('Server exited.')
                    time.sleep(3)
                else:raise RuntimeError('Server did not become ready.')
                print(context_caption(q))
            else:print('Context saved. Check active size after starting.')
        except BaseException:
            print('Restoring original container…',flush=True)
            if new:
                run('docker','stop',new,timeout=90)
                set_policy(new,'no')
                run('docker','rename',new,'kc-backup-failed-'+new[:12])
            if renamed:run('docker','rename',cid,p['name'])
            set_policy(cid,policy(p))
            if active:run('docker','start',cid,timeout=120)
            raise
        print('Previous container retained stopped as',parked)


def legacy(plan_only=False,options=None):
    before=original_profile()
    options=options or {}
    if before['id']!=options.get('id',before['id']) or before['bind']!=options.get('old',before['bind']):
        raise ValueError('Original instance changed. Refresh and retry.')
    p=dict(before,bind=options.get('bind',before['bind']))
    enabling=before['bind']==LOCAL and p['bind']==LAN
    root=Path(p['path'])
    if enabling and (before.get('key_present') or not saved_key(root) and any(os.path.lexists(root/n) for n in ('api-key','api-key.env'))):
        raise ValueError('Unexpected existing key files or local authentication. Inspect before enabling LAN.')
    if enabling and saved_key(root):p['key_ok']=True
    print("Existing:",p['image'],p['model'],'GPU',p['gpu'],'context',p['ctx'],p['bind']+':'+p['port'],flush=True)
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'install.sh'
        download_installer(path)
        print('Reading installer choices in dry-run mode…',flush=True)
        menu=preview(path,[])
        args=config_args(menu,p)
        if options:args.append('--with-bridge' if options['bridge'] else '--no-bridge')
        print('Targeted dry run:',*args,flush=True)
        plan=preview(path,args)
        for line in plan.splitlines():
            if re.search(r'installer \(dry run|taking setup|ok\s+server \d+:|stopping |docker rm |error|warning|restart=|Kindi is running',line,re.I):
                print(clean(line))
        key_planned=verify_plan(plan,p)
        print('Verified proposed settings. Network',before['bind'],'->',p['bind'])
        print('One server: kindi |',p['model'],'| GPU',p['gpu'],'| context',p['ctx'],'| exact head')
        print('Address',p['bind']+':'+p['port'],'| data',p['path'])
        fresh=enabling and not saved_key(root)
        if fresh:print('LAN requires a new key. Commander will check the plan again after backup and key setup.')
        elif p['bind']=='0.0.0.0':
            print('Saved LAN key matches current container:',p['key_ok'])
            print('Planned LAN key matches current container:',key_planned)
            if not key_planned:print('Update blocked. Expected one matching LAN key in the original environment file or Docker settings.')
            else:print('LAN checks passed. Commander will check the key again after installation.')
        backup_plan(p['id'])
        if plan_only:
            print('Dry run complete. No upgrade requested.')
            return
        if not fresh and p['bind']=='0.0.0.0' and not (key_planned and p['key_ok']):
            raise ValueError('Cannot confirm LAN authentication configuration. No changes made.')
        print('After confirmation Commander backs up kindi, briefly stopping it. Installation will interrupt clients again.')
        print('This path has no automatic rollback. Review the plan before continuing.')
        if input('Type UPGRADE to proceed: ')!='UPGRADE':
            print('Cancelled before upgrading.');return
        prior=saved_key(root)
        new_key=generate_key() if fresh else None
        def unchanged():
            return original_profile()==before and saved_key(root)==prior and (fresh or p['bind']==LOCAL or verify_plan(plan,p))
        if not unchanged():raise ValueError('Original settings or LAN authentication changed. Run the preview again.')
        if 'policy' in p:
            peers=instances()
            original=next(x for x in peers if x['id']==p['id'])
            guard(original,peers,True)
            guard(dict(original,policy='unless-stopped'),peers,True)
        saved=create_backup(p['id'])
        if not unchanged():raise ValueError('Settings changed during backup. Update stopped.')
        if fresh:
            for filename,data in [('api-key',new_key),('api-key.env','KINDI_API_KEY='+new_key)]:
                with os.fdopen(os.open(root/filename,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w') as f:f.write(data+'\n')
            p['key_ok']=True
            prior=new_key
            if not verify_plan(preview(path,args),p):raise ValueError('Unable to confirm LAN protection. Key saved but installer stopped.')
        print('Enabling extended uv download timeout for matching Kindi builds.',flush=True)
        sp.run(['bash',str(path),*args],cwd=folder,check=True,env=installer_environment(folder))
        if 'policy' in p and p['policy']!='unless-stopped':
            after=original_profile()
            set_policy(after['id'],p['policy'])
        check_replacement(p,prior)
        rotate(saved)

def create_checked(p,path,user,key,expected=None):
    if p['bind']==LAN and (not key or key.lower()=='none'):raise ValueError('LAN requires a key.')
    args=command(p,path,user)
    if key:os.environ['KINDI_API_KEY']=key
    try:cid=run(*args,timeout=90)
    finally:os.environ.pop('KINDI_API_KEY',None)
    try:
        d,q=inspect_server(cid)
        if (q['name']!='kindi-'+p['slug'] or Path(q['path']).resolve()!=Path(path).resolve() or env_key(d)!=key
            or any(str(q[k])!=str(p[k]) for k in ('bind','port','ctx','model','gpu'))
            or policy(q)!=p.get('policy','unless-stopped') or (expected and d['Image']!=expected)):
            raise ValueError('Replacement configuration mismatch. Refusing to start.')
    except BaseException:
        run('docker','rm',cid)
        raise
    if key:print('LAN enabled. Reopen Details and choose Copy API key.')
    return cid

def upgrade(cid,options=None):
    local()
    options=options or {}
    d=json.loads(run('docker','inspect','--type','container',cid))[0]
    p=parse(d)
    if not p or p['id']!=cid or not p['managed'] or p['state'] not in ('created','exited','running') or p['image']!=IMAGE:raise ValueError('Unsupported instance.')
    if p['compose'] or p['bind'] not in (LOCAL,LAN) or options.get('old',p['bind'])!=p['bind']:
        raise ValueError('Custom or changed network settings. Refresh and retry.')
    target=options.get('bind',p['bind'])
    if target not in (LOCAL,LAN):raise ValueError('Invalid network choice.')
    p['slug']=p['name'].removeprefix('kindi-')
    if not Path(p['path']).is_dir() or not p['path'] or not valid_id(p['model']) or not re.fullmatch(INSTANCE_NAME,p['name']):raise ValueError('Check model and data mount.')
    pull=options.get('pull',True)
    if pull:sp.run(['docker','pull',IMAGE],check=True)
    verify_catalog(p['model'])
    image=run('docker','image','inspect','--format','{{.Id}}',IMAGE)
    if not pull and image!=d['Image'] and target!=p['bind']:
        raise ValueError('The image tag changed. Review with image upgrade enabled.')
    if (not pull or image==d['Image']) and target==p['bind']:
        print('No container replacement needed.')
        if options.get('bridge'):install_bridge(p)
        return
    key=''
    if target==LAN:
        key=env_key(d) if p['bind']==LAN else generate_key()
        if not key or key.lower()=='none':raise ValueError('Missing network key.')
    print('Network',p['bind'],'->',target,'port',p['port'],'| Bridge', 'install/update' if options.get('bridge') else 'unchanged')
    p['bind']=target
    active=p['state']=='running'
    guard(*current_instance(p),starting=active)
    backup_plan(cid)
    backup='kc-backup-'+cid[:12]+'-'+str(int(time.time()))
    print('Updating',p['name'],'\nOld container will remain as',backup,'\nAutomatic backup includes:',p['path'])
    if input('Type UPDATE to replace the container: ')!='UPDATE':
        print('Cancelled before replacement.');return
    renamed=False;new=None
    if backup_info(cid)[1]['state']!=p['state']:raise RuntimeError('State changed. Refresh and retry.')
    saved=create_backup(cid,keep_stopped=True)
    try:
        set_policy(cid,'no')
        run('docker','rename',cid,backup);renamed=True
        new=create_checked(p,p['path'],d['Config']['User'],key,image)
        if active:
            run('docker','start',new,timeout=90)
            print('Waiting up to five minutes for /health …',flush=True)
            for _ in range(100):
                if ready(p):break
                if run('docker','inspect','--format','{{.State.Running}}',new)!='true':raise RuntimeError('New instance exited.')
                time.sleep(3)
            else:raise RuntimeError('Readiness timeout.')
        print('Updated.', 'Ready.' if active else 'Left stopped. Verify after starting.')
    except BaseException as e:
        print('Replacement failed:',e)
        if new:
            try:
                result=sp.run(['docker','logs','--tail','30',new],capture_output=True,text=True,errors='replace',timeout=6)
                print('Replacement container diagnostics:')
                for line in (result.stdout+'\n'+result.stderr).splitlines():print(clean(line))
            except Exception:print('Replacement logs unavailable.')
        print('Attempting to restore old container',cid,flush=True)
        if new:
            run('docker','stop',new,timeout=90)
            set_policy(new,'no')
            run('docker','rename',new,'kc-backup-failed-'+new[:12])
        if renamed:run('docker','rename',cid,p['name'])
        set_policy(cid,policy(p))
        if active:run('docker','start',cid,timeout=90)
        print('Original container restored. Check service health.')
        raise
    rotate(saved)
    if options.get('bridge'):
        try:install_bridge(p)
        except Exception:
            print('Server changes completed. Only Bridge setup failed. Retry with image upgrade unchecked.')
            raise

def deletable(p):
    if p.get('compose') or p['state'] not in ('running','exited','created'):return False
    if p['managed']:
        return p['image']==IMAGE and bool(re.fullmatch(INSTANCE_NAME,p['name']))
    return p['name']=='kindi' and bool(re.fullmatch(r'kindi:v?[\d.]+',p['image']))

DELETE_FIELDS=('id','name','path','model','gpu','port','image','state','managed','bind')

def delete_target(spec,stopped=False):
    cid=spec['id']
    if not re.fullmatch('[a-f0-9]{64}',cid):raise ValueError('Invalid container ID.')
    d,p=inspect_server(cid)
    expected='exited' if stopped and spec['state']=='running' else spec['state']
    if (not deletable(p) or p['state']!=expected or
        any(spec[k]!=p[k] for k in DELETE_FIELDS if k!='state')):
        raise ValueError('Instance changed. Refresh and reopen Details.')
    if not p['managed'] and original_profile()['id']!=cid:raise ValueError('Cannot verify original installation.')
    if d['HostConfig'].get('AutoRemove'):raise ValueError('Automatic removal is enabled. Use the original deployment tool.')
    return d,p

def related(a,b):
    return a==b or a in b.parents or b in a.parents

def docker_inventory():
    local()
    ids=run('docker','ps','-aq','--no-trunc').split()
    result=[]
    for i in range(0,len(ids),40):
        group=ids[i:i+40]
        found=json.loads(run('docker','inspect','--type','container',*group,timeout=25))
        if {x['Id'] for x in found}!=set(group):raise ValueError('Docker inventory changed. Scan again.')
        for d in found:
            cfg=d['Config']
            result.append(dict(id=d['Id'],name=d['Name'].lstrip('/'),state=d['State']['Status'],
                image=d['Image'],tag=cfg['Image'],labels=cfg.get('Labels') or {},
                mounts=[(Path(m['Source']).resolve(),m['Destination']) for m in d.get('Mounts',[]) if m.get('Source')]))
    return result

def recovery(d):
    return bool(re.fullmatch(r'kc-backup-(?:[a-f0-9]{12}-[0-9]+|(?:context|failed)-[a-f0-9]{12})',d['name'])
        and (d['tag']==IMAGE or re.fullmatch(r'kindi:v?[0-9.]+',d['tag']))
        and not d['labels'].get('com.docker.compose.project') and any(dest=='/data' for _,dest in d['mounts']))

def image_inventory():
    ids=sorted(set(run('docker','image','ls','-aq','--no-trunc').split()))
    for i in range(0,len(ids),40):
        for d in json.loads(run('docker','image','inspect',*ids[i:i+40],timeout=25)):
            tags=sorted(t for t in d.get('RepoTags') or [] if t!='<none>:<none>')
            cfg=d.get('Config') or {}
            labels=cfg.get('Labels') or {}
            command=(cfg.get('Entrypoint') or [])+(cfg.get('Cmd') or [])
            if tags:
                if not all(re.fullmatch(r'(?:ghcr.io/ahtx/)?kindi:[\w.-]+',t) for t in tags):continue
            elif not ('kindi.source' in labels or str(labels.get('org.opencontainers.image.source','')).rstrip('/')=='https://github.com/ahtx/kindi'
                or any(str(x).startswith('kindi.') for x in command)):continue
            if re.fullmatch('sha256:[a-f0-9]{64}',d['Id']):yield d['Id'],tags,int(d['Size'])

def folder_users(path,containers,skip=None):
    return sorted(d['name'] for d in containers if d['id']!=skip and any(related(path,src) for src,_ in d['mounts']))

MARKER='.kindi-commander-owner'

def marker_content(path):
    info=path.stat()
    return json.dumps(['kindi-commander-v1',str(path.resolve()),info.st_dev,info.st_ino]).encode()

def mark_folder(path):
    # Called only immediately after successful exclusive creation of a new directory.
    with (path/MARKER).open('xb') as stream:
        stream.write(marker_content(path))

def marked_folder(path):
    try:
        expected=marker_content(path)
        marker=path/MARKER
        if not stat.S_ISREG(marker.lstat().st_mode):return False
        fd=os.open(marker,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(fd)
            return (stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_uid==os.getuid()
                    and stream.read(len(expected)+1)==expected)
    except (OSError,ValueError):return False

def safe_folder(path):
    home=Path.home().resolve()
    if (not shutil.which('gio') or not path.is_absolute() or len(path.parts)<4 or path.resolve()!=path
        or not path.is_dir() or path.is_mount() or path==home or path in home.parents
        or not re.fullmatch(INSTANCE_SLUG,path.name)):
        raise ValueError('Cannot safely move this folder. Keep the folder in place.')
    info=path.stat()
    if info.st_uid!=os.getuid():raise ValueError('Folder ownership mismatch.')
    reserved=[home/'.kindi',STATE_DIR,LOGDIR,PREFS.parent,home/'.local/share/Trash']
    reserved.extend(Path(x) for x in preferences()['locations'])
    if any(related(path,x.resolve()) for x in reserved):raise ValueError('Overlaps application data or backups.')
    return info.st_dev,info.st_ino,info.st_mtime_ns

def trash_identity(spec):
    if not spec['managed']:raise ValueError('The original data folder is protected.')
    path=Path(spec['path'])
    if path.name!=spec['name'].removeprefix('kindi-'):raise ValueError('Unexpected model folder.')
    identity=safe_folder(path)
    if not marked_folder(path):raise ValueError('Unmarked or moved folder. Delete the instance only.')
    disk_files(path)
    users=folder_users(path,docker_inventory(),skip=spec['id'])
    if users:raise ValueError('Folder also mounted by '+', '.join(users)+'. Review recovery containers under Storage or keep the folder.')
    # A running server may write to this directory during shutdown.
    return identity[:2]

def disk_files(path):
    def fail(e):raise e
    files=[]
    for root,dirs,names in os.walk(path,onerror=fail):
        for name in dirs+names:
            child=Path(root)/name
            st=child.lstat()
            if stat.S_ISDIR(st.st_mode) and child.is_mount():raise ValueError('Contains a mount point.')
            if stat.S_ISREG(st.st_mode):
                files.append((st.st_dev,st.st_ino,st.st_blocks*512,st.st_nlink))
    return sorted(files)

def disk_estimate(rows):
    # Count hard links only when all names for the inode are selected.
    files={};images=0
    for item in rows:
        if item['kind']=='Image':images+=item['size']
        for dev,ino,size,links in item.get('files',[]):
            files.setdefault((dev,ino),[0,size,links])[0]+=1
    return sum(n for count,n,links in files.values() if count==links)+images

def human_size(n):
    if n is None:return '—'
    if n>=GIB:return gib(n)
    return f'{n/1048576:,.1f} MiB' if n else '0 B'

def storage_scan(extra=None):
    containers=docker_inventory()
    items=[];notes=[]
    def add(kind,key,name,state,enabled=False,size=None,**kw):
        items.append(dict(kind=kind,key=str(key),name=str(name),state=state,enabled=enabled,size=size,**kw))
    roots={BASE}
    if extra:roots.add(Path(extra))
    paths=set()
    for d in containers:
        data=[src for src,dest in d['mounts'] if dest=='/data']
        if recovery(d):
            stopped=d['state'] in ('created','exited')
            add('Recovery',d['id'],d['name'],d['state']+'  •  '+str(data[0]),stopped,identity=(d['image'],d['state'],str(data[0])))
        if d['labels'].get(LABEL) or recovery(d):paths.update(data)
    for root in roots:
        try:
            if root.is_dir() and root.resolve()==root:
                paths.update(x for x in root.iterdir() if not x.is_symlink() and x.is_dir() and not x.name.startswith('.'))
        except OSError:notes.append('Cannot read '+str(root))
    for folder in sorted(paths):
        users=folder_users(folder,containers)
        status='In use by '+', '.join(users) if users else 'Unreferenced'
        try:
            ident=safe_folder(folder)
            if not users and not marked_folder(folder):
                add('Folder',folder,folder,'No matching Commander marker - protected');continue
            if not users and not model_evidence(folder):
                add('Folder',folder,folder,'Unrecognized folder • protected');continue
            files=disk_files(folder)
            add('Folder',folder,folder,status,not users,sum(x[2] for x in files),identity=ident,files=files)
        except (OSError,ValueError) as e:add('Folder',folder,folder,'Protected • '+str(e))
    try:
        for iid,tags,size in image_inventory():
            users=sorted(d['name'] for d in containers if d['image']==iid)
            name=(', '.join(tags) or 'Untagged Kindi')+'  '+iid[7:19]
            state='Used by '+', '.join(users) if users else 'Unused' if len(tags)<2 else 'Multiple tags • protected'
            add('Image',iid,name,state,not users and len(tags)<2,size,identity=tags)
    except Exception as e:notes.append('Images unavailable: '+str(e)[:110])
    for location in preferences()['locations']:
        try:
            rows,_=history_rows(Path(location))
            for path,m,pin in rows:
                files=disk_files(path)
                add('Backup',path,path,'Protected' if pin else 'Saved backup',not pin,sum(m['sizes'].values()),identity=m,files=files)
        except (OSError,ValueError,RuntimeError) as e:notes.append('Skipped '+location+' • '+str(e)[:90])
    return items,notes

def model_evidence(path):
    # Only recognize model trees under the selected parent. Never follow links.
    for folder in (path,path/'models'):
        if folder.is_symlink() or not folder.is_dir():continue
        for child in folder.iterdir():
            if child.is_symlink():continue
            if child.is_file() and re.search(r'\.gguf(?:\.part|\.partial|\.tmp)?$',child.name,re.I):return True
            if child.is_dir() and re.fullmatch(r'(?:pack|state)-(?:bonsai2?-)?[249]b(?:-cuda\d+)?',child.name):return True
    return False

def clean_storage(selected,extra=None):
    with operation_lock():
        fresh,_=storage_scan(extra)
        index={(x['kind'],x['key']):x for x in fresh}
        if not selected or len({(x['kind'],x['key']) for x in selected})!=len(selected):raise ValueError('Invalid selection.')
        for x in selected:
            if not x['enabled'] or index.get((x['kind'],x['key']))!=x:raise ValueError('Selection changed. Scan and review again.')
        count=0
        for x in sorted(selected,key=lambda row:row['kind']=='Backup'):
            kind,key=x['kind'],x['key']
            try:
                if kind=='Folder':
                    path=Path(key)
                    if folder_users(path,docker_inventory()) or safe_folder(path)!=x['identity'] or not marked_folder(path) or not model_evidence(path):
                        raise ValueError('Folder changed or is now in use.')
                    run('gio','trash','--',key,timeout=120)
                elif kind=='Backup':
                    path=Path(key)
                    ensure_selection(path,x['identity'])
                    remove_files(path,x['identity'])
                elif kind=='Recovery':
                    d=next((d for d in docker_inventory() if d['id']==key),None)
                    if not d or not recovery(d) or d['name']!=x['name'] or d['state'] not in ('created','exited'):
                        raise ValueError('Recovery container changed.')
                    run('docker','rm',key,timeout=90)
                elif kind=='Image':
                    if any(d['image']==key for d in docker_inventory()):raise ValueError('Image is now in use.')
                    if (key,x['identity'],x['size']) not in image_inventory():raise ValueError('Image tags changed.')
                    run('docker','image','rm','--no-prune',key,timeout=120)
                else:raise ValueError('Unsupported item.')
                count+=1
                record('Storage cleanup '+kind+' '+x['name'])
            except Exception as e:raise RuntimeError(f'Completed {count} of {len(selected)}. Stopped at {x["name"]}. {e}') from e
        return f'Cleaned {count} selected item(s). Review the refreshed list.'

def matching_backups(spec):
    matches=[];skipped=[]
    for location in preferences()['locations']:
        try:rows,_=history_rows(Path(location))
        except (OSError,ValueError,RuntimeError):
            skipped.append(location+' (unavailable)');continue
        for path,m,pinned in rows:
            if m['instance']!=spec['name']:continue
            if pinned:
                skipped.append(str(path)+' (protected)');continue
            try:
                raw=(path/'container.json').read_bytes()
                if hashlib.sha256(raw).hexdigest()!=m['sha256']['container.json']:raise ValueError()
                previous=parse(json.loads(raw)[0])
                if not previous or any(previous[k]!=spec[k] for k in ('id','name','path','managed','model')):raise ValueError()
            except (OSError,ValueError,KeyError,IndexError,TypeError):
                skipped.append(str(path)+' (different or unverified instance)');continue
            matches.append((path,m))
    return matches,skipped


def delete_instance(spec):
    local()
    d,p=delete_target(spec)
    cid=p['id']
    trash=spec['trash']
    purge=spec.get('purge',False)
    if purge and (not trash or spec['backup']):raise ValueError('Invalid deletion options.')
    matches,skipped=matching_backups(spec) if purge else ([],[])
    identity=trash_identity(spec) if trash else None
    if trash and (len(d.get('Mounts',[]))!=1 or d['Mounts'][0].get('Type')!='bind'):
        raise ValueError('Unexpected mounts. Leave the folder in place.')
    print('Delete container',p['name'],'|',p['model'],'| port',p['port'],'|',p['state'])
    print('Move to Trash:' if trash else 'Keep data folder:',p['path'])
    print('Keep images, Bridge and all other containers.')
    if purge:
        for path,m in matches:print('Permanently delete backup:',path)
        for explanation in skipped:print('Skip:',explanation)
        if not matches:print('No matching unprotected backups to remove.')
    else:print('Keep all existing backups.')
    if spec['backup']:backup_plan(cid)
    else:print('No new backup. Container settings and its API key may be lost.')
    if input('Type DELETE to confirm this plan: ').strip()!='DELETE':
        print('Cancelled. Nothing removed.');return
    delete_target(spec)
    for path,m in matches:
        ensure_selection(path,m)
        if protected(path):raise ValueError('Backup protection changed. Cancelled.')
    if trash and trash_identity(spec)!=identity:raise ValueError('Data folder changed. Cancelled.')
    active=p['state']=='running'
    if spec['backup']:
        # Deliberately skip rotation so deletion never prunes older recovery points.
        create_backup(cid,keep_stopped=True)
    elif active:run('docker','stop',cid,timeout=120)
    try:
        delete_target(spec,stopped=True)
        if trash and trash_identity(spec)!=identity:raise ValueError('Data folder changed. Cancelled.')
        run('docker','rm',cid,timeout=90)
    except Exception:
        if active:
            try:
                delete_target(spec,stopped=True)
                run('docker','start',cid,timeout=120)
                print('Removal failed. Original container restarted.')
            except Exception:print('Could not confirm restart. Refresh and check Docker.')
        raise
    print('Deleted container',p['name'],flush=True)
    if trash:
        try:
            if trash_identity(spec)!=identity:raise ValueError('Folder changed or is shared.')
            run('gio','trash','--',p['path'],timeout=120)
            print('Model folder moved to Trash. Emptying Trash is a separate action.')
        except Exception as exc:
            raise RuntimeError('Container removed. Check the original path and Trash. No backups removed. '+str(exc)) from exc
    else:print('Data retained. Use a different folder or move this one before reusing the same path.')
    for path,m in matches:
        ensure_selection(path,m)
        remove_files(path,m)
        print('Removed backup:',path)
    print('Refresh Commander to see the change.')

def storage_window(app):
    w=tk.Toplevel(app.r,bg=BG)
    w.title('Storage Management')
    w.geometry(f'{min(1080,w.winfo_screenwidth()-40)}x{min(675,w.winfo_screenheight()-80)}')
    w.minsize(760,490)
    head=panel(w,INK,padx=18,pady=14);head.pack(fill='x')
    label(head,'Storage Management',15,WHITE,True).pack(side='left')
    main=panel(w,BG,padx=16,pady=14);main.pack(fill='both',expand=True)
    tools=panel(main,BG);tools.pack(fill='x')
    category=tk.StringVar(w,'All items')
    picker=ttk.Combobox(tools,state='readonly',textvariable=category,width=18,values=['All items','Available cleanup','Folder','Recovery','Image','Backup'])
    picker.pack(side='left')
    total=label(main,'',10,INK,True,wraplength=890);total.pack(anchor='w',pady=(10,2))
    source=label(main,'',9,MUTED,wraplength=930);source.pack(anchor='w',pady=(0,8))
    table=panel(main);table.pack(fill='both',expand=True)
    view=ttk.Treeview(table,columns=('kind','name','size','status'),show='headings',selectmode='extended')
    for key,title,width in [('kind','Type',90),('name','Item',390),('size','Size',110),('status','Status or dependency',315)]:
        view.column(key,width=width,minwidth=75,anchor='w')
        view.heading(key,text=title,anchor='w')
    v=ttk.Scrollbar(table,orient='vertical',command=view.yview)
    h=ttk.Scrollbar(table,orient='horizontal',command=view.xview)
    view.configure(yscrollcommand=v.set,xscrollcommand=h.set)
    v.pack(side='right',fill='y');h.pack(side='bottom',fill='x');view.pack(fill='both',expand=True)
    view.tag_configure('locked',foreground=MUTED)
    view.tag_configure('ready',foreground=TEAL)
    status=label(main,'',9,INK,wraplength=900);status.pack(anchor='w',pady=(7,3))
    label(main,'Ctrl or Shift selects multiple rows. Teal items are eligible. Estimates include full Docker image sizes, which can share layers. Folders use Trash and take space until emptied.',9,MUTED,wraplength=900).pack(anchor='w')
    bottom=panel(main,BG);bottom.pack(fill='x',pady=(8,0))
    selected_size=label(bottom,'',10,TEAL,True);selected_size.pack(side='left')
    rows=[];visible={};extra=[None];busy=[False];cleaning=[False]
    def selection(*_):
        chosen=[visible[i] for i in view.selection() if i in visible]
        ok=bool(chosen) and all(x['enabled'] for x in chosen)
        review.config(state='normal' if ok and not busy[0] else 'disabled')
        selected_size.config(text=(f'{len(chosen)} selected   •   ~'+human_size(disk_estimate(chosen)) if ok else
            'Selection includes protected items' if chosen else 'Select items to review'))
        return chosen if ok else []
    def paint(*_):
        visible.clear()
        for i in view.get_children():view.delete(i)
        kind=category.get()
        for x in rows:
            if kind not in ('All items',x['kind']) and not (kind=='Available cleanup' and x['enabled']):continue
            i=view.insert('','end',values=(x['kind'],x['name'],human_size(x['size']),x['state']),tags=('ready' if x['enabled'] else 'locked',))
            visible[i]=x
        selection()
    def lock(value):
        busy[0]=value
        for button in (scan,folder):button.config(state='disabled' if value else 'normal')
        picker.config(state='disabled' if value else 'readonly')
        selection()
    def refresh(message=''):
        lock(True);status.config(text='Scanning Docker, model folders and backup locations…',fg=MUTED)
        def done(result):
            rows.clear()
            if isinstance(result,Exception):
                total.config(text='Scan unavailable');status.config(text=str(result),fg=RED)
            else:
                found,notes=result;rows.extend(found)
                eligible_rows=[x for x in rows if x['enabled']]
                backups=[x for x in rows if x['kind']=='Backup']
                total.config(text=f'{len(eligible_rows)} eligible   /   Estimated cleanup ~{human_size(disk_estimate(eligible_rows))}   /   Backup files {human_size(sum(x["size"] for x in backups))} logical')
                source.config(text='Model parents: ~/Kindi'+(', '+str(extra[0]) if extra[0] else '')+'   •   All configured backup locations')
                status.config(text='  '.join([message,*notes]) or 'To release a shared folder, remove only unwanted recovery containers and rescan.',fg=RED if notes else INK)
            paint();lock(False)
        background(w,lambda:storage_scan(extra[0]),done)
    def choose():
        directory=filedialog.askdirectory(parent=w,title='Choose the parent containing Kindi instance folders')
        if directory:
            root=Path(directory).resolve()
            if root in (Path('/'),Path.home().resolve()):
                messagebox.showerror('Choose a dedicated folder','Select a dedicated parent directory for model folders.',parent=w);return
            extra[0]=root
            refresh()
    def cleanup():
        chosen=selection()
        if not chosen or busy[0]:return
        if len(chosen)>12:
            messagebox.showinfo('Review cleanup','Review up to 12 items at a time.',parent=w);return
        dialog=tk.Toplevel(w,bg=WHITE,padx=16,pady=16);dialog.title('Review cleanup');dialog.transient(w);dialog.grab_set()
        label(dialog,'Review selected items',14,INK,True).pack(anchor='w')
        label(dialog,'Folders go to Ubuntu Trash. Removing a recovery container loses that rollback option. Selected backups and Docker images are permanently removed.',10,RED,wraplength=550).pack(anchor='w',pady=8)
        box=tk.Text(dialog,width=72,height=11,wrap='word')
        box.pack(fill='both',expand=True)
        for x in chosen:box.insert('end',('Move to Trash' if x['kind']=='Folder' else 'Remove '+x['kind'])+'  •  '+x['name']+'\n\n')
        box.config(state='disabled')
        line=panel(dialog);line.pack(fill='x',pady=8)
        label(line,'Type DELETE to confirm').pack(side='left')
        confirmation=tk.StringVar(dialog,'')
        entry=ttk.Entry(line,width=12,textvariable=confirmation);entry.pack(side='left',padx=8)
        def execute():
            if entry.get()!='DELETE':return
            dialog.destroy()
            cleaning[0]=True
            lock(True);status.config(text='Rechecking dependencies and cleaning selected items…')
            def done(result):
                cleaning[0]=False
                if isinstance(result,Exception):messagebox.showerror('Cleanup interrupted',str(result),parent=w)
                refresh('Cleanup interrupted.' if isinstance(result,Exception) else result)
                app.refresh()
            background(w,lambda:clean_storage(chosen,extra[0]),done)
        go=btn(line,'Clean selected',execute,'#a13226',WHITE);go.pack(side='right');go.config(state='disabled')
        confirmation.trace_add('write',lambda *_:go.config(state='normal' if entry.get()=='DELETE' else 'disabled'))
        btn(line,'Cancel',dialog.destroy).pack(side='right',padx=4)
    scan=btn(head,'Rescan',refresh,'#64e3c7');scan.pack(side='right')
    folder=btn(tools,'Scan another parent…',choose);folder.pack(side='left',padx=10)
    btn(tools,'Backup history',lambda:backup_history(app)).pack(side='right')
    review=btn(bottom,'Review cleanup…',cleanup,'#a13226',WHITE);review.pack(side='right')
    picker.bind('<<ComboboxSelected>>',paint);view.bind('<<TreeviewSelect>>',selection)
    w.protocol('WM_DELETE_WINDOW',lambda:None if cleaning[0] else w.destroy())
    refresh()

def delete_dialog(parent,p):
    w=tk.Toplevel(parent,bg=WHITE,padx=20,pady=18)
    w.title('Delete instance');w.transient(parent);w.grab_set()
    label(w,'Delete '+p['name']+'?',14,INK,True,wraplength=490).pack(anchor='w')
    label(w,f"{p['model']}   /   Port {p['port']}   /   {p['state']}",10,TEAL).pack(anchor='w',pady=6)
    label(w,'The selected container will stop. Docker will remove its settings and logs. Shared images, Bridge and other containers stay in place.',10,MUTED,wraplength=500).pack(anchor='w',pady=4)
    choice=tk.IntVar(w,0);backup=tk.BooleanVar(w,True)
    notes=label(w,'',9,RED,wraplength=500)
    def toggle():
        purge=choice.get()==2
        if purge:backup.set(False)
        elif check.cget('state')=='disabled':backup.set(True)
        check.config(state='disabled' if purge else 'normal')
        notes.config(text=('Unprotected backups for this exact container ID will be permanently deleted. No new backup will be created.' if purge else
            'The model folder stays in place.' if not choice.get() else 'Only an unshared folder can go to Trash. Review recovery containers in Storage.'))
    can_trash=p['managed'] and p.get('path') and marked_folder(Path(p['path']))
    if not can_trash:
        label(w,'Folder protected. Only the container can be removed here.',10,MUTED).pack(anchor='w')
    for i,title in enumerate(['Delete instance only','Delete instance and model files','Delete instance, model files and associated backups']):
        tk.Radiobutton(w,text=title,bg=WHITE,value=i,variable=choice,anchor='w',command=toggle,
            state='normal' if i==0 or can_trash else 'disabled').pack(anchor='w',pady=2)
    check=tk.Checkbutton(w,text='Create and verify a backup first',variable=backup,bg=WHITE)
    check.pack(anchor='w',pady=6)
    label(w,p['path'] or 'No model folder detected',9,MUTED,wraplength=500).pack(anchor='w')
    notes.pack(anchor='w',pady=4);toggle()
    label(w,'Model files go to Ubuntu Trash. Confirm with DELETE after reviewing the terminal preview.',10,INK,wraplength=500).pack(anchor='w',pady=8)
    row=panel(w);row.pack(fill='x')
    def proceed():
        spec={k:p[k] for k in DELETE_FIELDS}
        terminal('--delete',json.dumps(dict(spec,backup=backup.get(),trash=choice.get()>0,purge=choice.get()==2)))
        parent.destroy()
    btn(row,'Review deletion in terminal',proceed,'#a13226',WHITE).pack(side='right')
    btn(row,'Cancel',w.destroy).pack(side='right',padx=8)
    w.bind('<Escape>',lambda _:w.destroy())


def maintenance(mode,value):
    with operation_lock():
        configure()
        if mode=='--advanced':advanced(json.loads(value))
        elif mode=='--refresh-image':
            local()
            sp.run(['docker','pull',IMAGE],check=True)
            print('Refresh complete. Reopen New instance to read the updated catalog.')
        elif mode=='--delete':delete_instance(json.loads(value))
        elif mode=='--context':adjust_context(value)
        elif mode=='--install':install(json.loads(value))
        elif mode in ('--legacy','--upgrade') and value.startswith('{'):
            opts=json.loads(value)
            if not re.fullmatch('[a-f0-9]{64}',opts['id']) or opts['bind'] not in (LOCAL,LAN):raise ValueError('Invalid selection.')
            if mode=='--legacy':legacy(False,opts)
            else:upgrade(opts['id'],opts)
        elif mode in ('--legacy','--plan'):legacy(mode=='--plan')
        elif mode=='--backup' and re.fullmatch('[a-f0-9]{64}',value):backup_only(value)
        elif mode=='--upgrade' and re.fullmatch('[a-f0-9]{64}',value):upgrade(value)
        else:raise ValueError('Invalid operation.')


def readfile(file):
    try: return file.read_text().strip()
    except OSError: return ''

def inventory():
    gs=[]
    warning=''
    try:
        gs=cards()
        for g in gs: g.update(driver='nvidia',selectable=True)
    except Exception as e: warning='NVIDIA telemetry unavailable. '+str(e)[:145]
    buses={}
    if gs:
        try:
            for u,b in csv.reader(run('nvidia-smi','--query-gpu=uuid,pci.bus_id','--format=csv,noheader').splitlines(),skipinitialspace=True):
                buses[b.lower()[-12:]]=u
        except Exception: pass
    for device in sorted(Path('/sys/bus/pci/devices').glob('*')):
        if not readfile(device/'class').startswith('0x03'): continue
        if device.name in buses or (gs and not buses and readfile(device/'vendor')=='0x10de'): continue
        try: name=run('lspci','-s',device.name).split(': ',1)[-1]
        except Exception: name='Display adapter '+device.name
        driver=(device/'driver').resolve().name if (device/'driver').exists() else 'No driver'
        def number(f,scale=1):
            v=readfile(f)
            return int(v)//scale if v.isdigit() else None
        temp=next((number(f,1000) for f in device.glob('hwmon/hwmon*/temp1_input')),None)
        gs.append(dict(name=name,index=device.name,id=device.name,driver=driver,selectable=False,
            total=number(device/'mem_info_vram_total',1048576),used=number(device/'mem_info_vram_used',1048576),
            temp=temp,load=number(device/'gpu_busy_percent')))
    return gs,warning

BG='#eff3f6'; WHITE='#ffffff'; INK='#152c42'; TEAL='#00796d'; MUTED='#52697d'; RED='#ae412b'
def panel(master,bg=WHITE,**kw):
    return tk.Frame(master,bg=bg,**kw)
def label(master,s,size=10,color=INK,bold=False,**kw):
    return tk.Label(master,text=s,bg=master['bg'],fg=color,font=('DejaVu Sans',size,'bold' if bold else 'normal'),
                    anchor='w',justify='left',**kw)
def btn(parent,text,cmd,bg='#e6eef3',fg=INK):
    return tk.Button(parent,text=text,command=cmd,bg=bg,fg=fg,activebackground='#b3e1d9',activeforeground=INK,
        relief='flat',bd=0,padx=13,pady=7,cursor='hand2',font=('DejaVu Sans',10,'bold'))
def assigned(g,p):
    ids=p.get('physical',p['gpu']).split(',')
    return g['selectable'] and (g['id'] in ids or g['index'] in ids)

def metric(v,suffix):
    return str(v)+suffix if str(v).isdigit() else '—'
RELEASE_URL='https://api.github.com/repos/ahtx/kindi/releases/latest'
CACHE=Path.home()/'.local/share/kindi-commander/versions.json'

def version_key(value):
    match=re.fullmatch(r'(?:kindi[-_ ]*)?v?(\d{1,6})\.(\d{1,6})(?:\.(\d{1,6}))?(?:-cuda)?',str(value).strip(),re.I)
    return tuple(int(i or 0) for i in match.groups()) if match else None

def latest_release(raw=False):
    import urllib.request
    req=urllib.request.Request(RELEASE_URL,headers={'Accept':'application/vnd.github+json','User-Agent':'Kindi-Commander/'+VERSION})
    with urllib.request.urlopen(req,timeout=7) as response:
        release=json.loads(response.read(1048576))
    key=version_key(release.get('tag_name'))
    if not key or release.get('draft') or release.get('prerelease'):
        raise ValueError('No stable version identified')
    if raw:return release['tag_name']
    return '.'.join(map(str,key))

def annotate(ps):
    try:
        cache=json.loads(CACHE.read_text())
        if not isinstance(cache,dict):cache={}
    except (OSError,ValueError):cache={}
    changed=False
    for p in ps:
        image_id=p.get('image_id')
        key=next((v for v in (version_key(x) for x in (
            p.get('version'),p['image'].split('/')[-1].partition(':')[2],
            p.get('label_version'),cache.get(image_id))) if v),None)
        if key:
            p['installed']='.'.join(map(str,key))
            if image_id and cache.get(image_id)!=p['installed']:
                cache[image_id]=p['installed']
                changed=True
    if changed:
        try:
            CACHE.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile('w',dir=CACHE.parent,delete=False) as f:
                json.dump(cache,f)
            os.replace(f.name,CACHE)
        except OSError:pass

def available(p,latest):
    local_key=version_key(p.get('installed'))
    remote_key=version_key(latest)
    return bool(local_key and remote_key and local_key<remote_key)

LOCAL='127.0.0.1'
LAN='0.0.0.0'
NETWORKS={'Local only  (127.0.0.1)':LOCAL,'LAN  (all interfaces, API key required)':LAN}

def network_options(w,row,bind,original=False,installed=False):
    if bind not in NETWORKS.values():raise ValueError('Unsupported network binding.')
    network=tk.StringVar(w,next(n for n,b in NETWORKS.items() if b==bind))
    bridge=tk.BooleanVar(w,False)
    label(w,'Network access',10,INK,True).grid(row=row,column=0,sticky='w',pady=6)
    ttk.Combobox(w,textvariable=network,values=list(NETWORKS),state='readonly',width=41).grid(row=row,column=1,sticky='ew')
    hint=label(w,'',9,MUTED,wraplength=485)
    hint.grid(row=row+1,column=0,columnspan=3,sticky='w')
    def show(*_):
        hint.config(text=('Only clients on this computer can connect.' if NETWORKS[network.get()]==LOCAL else
            'All IPv4 interfaces. Use a trusted LAN only. HTTP is unencrypted. '+
            ('Your existing key will be kept.' if bind==LAN else 'Commander generates a key if needed. Copy it in Details.')))
    network.trace_add('write',show);show()
    tk.Checkbutton(w,text='Install or update Kindi Bridge',variable=bridge,bg=WHITE).grid(row=row+2,column=0,columnspan=3,sticky='w',pady=(7,0))
    label(w,('Uses the original Kindi installer and its host workspace.' if original else
        'Dedicated host workspace for this instance. Requires pi and tmux.')+
        (' Already installed.' if installed else '')+' Unchecked leaves Bridge in place.',9,MUTED,wraplength=480).grid(row=row+3,column=0,columnspan=3,sticky='w')
    return lambda:dict(bind=NETWORKS[network.get()],bridge=bridge.get())

def bridge_home(name):
    if not re.fullmatch(INSTANCE_NAME,name):raise ValueError('Unexpected instance name.')
    return Path.home()/'.local/share/kindi-commander/bridges'/name

def upgrade_dialog(p):
    original=not p['managed']
    if (not original and not re.fullmatch(INSTANCE_NAME,p['name'])) or p.get('compose') or (original and p['name']!='kindi') or p.get('bind') not in NETWORKS.values():
        messagebox.showinfo('Custom setup','Use the original deployment tool for this instance.');return
    w=tk.Toplevel(bg=WHITE,padx=22,pady=18);w.title('Upgrade and settings');w.grab_set()
    label(w,p['name'],15,INK,True).grid(row=0,column=0,columnspan=3,sticky='w')
    label(w,f"{p['model']}   /   Port {p['port']}   /   {p['image']}",10,TEAL).grid(row=1,column=0,columnspan=3,sticky='w',pady=(4,12))
    installed=(Path.home()/'.local/bin/kindi-bridge' if original else bridge_home(p['name'])/'venv/bin/python').exists()
    options=network_options(w,2,p['bind'],original,installed)
    pull=tk.BooleanVar(w,True)
    if not original:
        tk.Checkbutton(w,text='Upgrade Kindi image too',variable=pull,bg=WHITE).grid(row=6,column=0,columnspan=3,sticky='w',pady=8)
    label(w,('Original install.sh upgrade with a targeted dry run. Only the single original server is supported.' if original else
        'Uncheck image upgrade to change settings only. The existing model folder, GPU, port and context are kept.')+
        ' Container replacement requires a backup and interrupts active clients.',9,MUTED,wraplength=480).grid(row=7,column=0,columnspan=3,sticky='w',pady=8)
    def go():
        spec=dict(options(),id=p['id'],old=p['bind'],pull=pull.get())
        terminal('--legacy' if original else '--upgrade',json.dumps(spec))
        w.destroy()
    btn(w,'Review in terminal',go,TEAL,WHITE).grid(row=8,column=0,columnspan=3,sticky='e',pady=6)

def generate_key():
    return secrets.token_hex(32)

def instance_key(p):
    local()
    d,current=inspect_server(p['id'])
    if (current['name']!=p['name'] or current['bind']!=LAN or p['bind']!=LAN
            or current['port']!=p['port']):
        raise ValueError('Instance changed.')
    key=env_key(d)
    if not key.strip() or key.strip().lower()=='none' or any(c in key for c in '\r\n\0'):
        raise ValueError('No usable key.')
    return key

def copy_secret(root,key):
    copy_text(root,key)
    digest=hashlib.sha256(key.encode()).digest()
    previous=getattr(root,'_key_timer',None)
    if previous is not None:root.after_cancel(previous)
    def expire():
        root._key_timer=None
        try:
            if hashlib.sha256(root.clipboard_get().encode()).digest()==digest:
                root.clipboard_clear()
        except (tk.TclError,UnicodeError):pass
    root._key_timer=root.after(60000,expire)

def key_controls(root,w,p):
    row=panel(w);row.pack(anchor='w',pady=4)
    def copy():
        button.config(state='disabled')
        status.config(text='Reading from Docker…')
        def finish(result):
            button.config(state='normal')
            if isinstance(result,Exception):
                status.config(text='Key unavailable. Refresh and reopen Details.')
                return
            try:copy_secret(root,result)
            except tk.TclError:
                status.config(text='Clipboard unavailable. Try again.')
                return
            status.config(text='Copied. Paste within 60 seconds.')
            w.after(60000,lambda:status.config(text='Clipboard history may retain a copy.') if root._key_timer is None else None)
        background(w,lambda:instance_key(p),finish)
    button=btn(row,'Copy API key',copy,TEAL,WHITE)
    button.pack(side='left')
    status=label(row,'Clipboard history may retain a copy.',9,MUTED)
    status.pack(side='left',padx=8)

def env_key(d):
    return next((x.partition('=')[2] for x in d['Config']['Env'] if x.startswith('KINDI_API_KEY=')),'')

def inspect_server(cid):
    d=json.loads(run('docker','inspect','--type','container',cid))[0]
    p=parse(d)
    if not p or p['id']!=cid:raise ValueError('Container changed. Refresh and try again.')
    return d,p

def install_bridge(p):
    home=bridge_home(p['name'])
    home.mkdir(mode=0o700,parents=True,exist_ok=True)
    if home.is_symlink():raise ValueError('Invalid Bridge folder.')
    home.chmod(0o700)
    venv=home/'venv'
    print('Installing a separate Bridge workspace in',home,flush=True)
    if not shutil.which('pi') and not (Path.home()/'.local/bin/pi').exists() or not shutil.which('tmux'):
        raise RuntimeError('Kindi is configured. Install pi and tmux first, then retry Bridge from Details with image upgrade unchecked.')
    if not (venv/'bin/python').exists():
        sp.run([sys.executable,'-m','venv',str(venv)],check=True)
    try:tag=latest_release(raw=True)
    except Exception:
        available=[(version_key(x.name[4:]),x.name[4:]) for x in (Path.home()/'.kindi').glob('src-*') if (x/'bridge/pyproject.toml').is_file() and version_key(x.name[4:])]
        if not available:raise
        tag=max(available)[1]
        print('Using locally available Bridge release',tag)
    if not re.fullmatch(r'v?\d+\.\d+\.\d+',tag):raise ValueError('Unexpected Bridge release.')
    src=Path.home()/'.kindi'/('src-'+tag.lstrip('v'))/'bridge'
    with tempfile.TemporaryDirectory() as tmp:
        if (src/'pyproject.toml').is_file() or (src/'setup.py').is_file():
            package=str(shutil.copytree(src,Path(tmp)/'bridge',ignore=shutil.ignore_patterns('.venv','__pycache__','.git')))
        else:
            package=f'https://github.com/ahtx/kindi/archive/refs/tags/{tag}.zip#subdirectory=bridge'
        sp.run([str(venv/'bin/python'),'-m','pip','install','--upgrade',package],check=True)
    bridge_entry(home)
    print('Bridge installed. Start the server, then choose Details > Open Bridge.')

def bridge_entry(home):
    venv=home/'venv/bin'
    for name in ('kindi-bridge','kindi_bridge','bridge'):
        if (venv/name).is_file():return [str(venv/name)]
    for module in ('kindi_bridge','bridge'):
        if sp.run([str(venv/'python'),'-I','-c','import importlib.util,sys;sys.exit(importlib.util.find_spec("'+module+'.__main__") is None)'],capture_output=True).returncode==0:
            return [str(venv/'python'),'-I','-m',module]
    raise ValueError('Bridge package has no recognized launcher. Check the installed release.')

def open_bridge(cid):
    local()
    d,p=inspect_server(cid)
    if not p['managed'] or p['state']!='running' or not ready(p):raise ValueError('Start this instance and wait for Ready first.')
    home=bridge_home(p['name'])
    cmd=bridge_entry(home)
    key=env_key(d)
    if p['bind']==LAN and not key:raise ValueError('Missing LAN key.')
    state=home/'.local/state/kindi-bridge'
    pi=state/'pi-agent'
    pi.mkdir(mode=0o700,parents=True,exist_ok=True)
    url='http://127.0.0.1:'+str(int(p['port']))+'/v1'
    model=p['model'].replace('bonsai-','bonsai2-')
    ctx=int(p.get('actual') or p['ctx'])
    provider=dict(baseUrl=url,api='openai-completions',apiKey='OPENAI_API_KEY',
        compat=dict(supportsDeveloperRole=False,supportsUsageInStreaming=False,thinkingFormat='qwen-chat-template',thinkingTokenBudgetField='thinking_budget_tokens'),
        models=[dict(id=model,name=model,reasoning=True,input=['text'],contextWindow=ctx,maxTokens=min(ctx,4096))])
    with tempfile.NamedTemporaryFile('w',dir=pi,delete=False) as out:
        json.dump(dict(providers={'kindi':provider}),out)
    os.replace(out.name,pi/'models.json')
    env=dict(os.environ,HOME=str(home),XDG_STATE_HOME=str(state.parent),XDG_CONFIG_HOME=str(home/'.config'),
             XDG_DATA_HOME=str(home/'.local/share'),TMUX_TMPDIR=str(home),PI_CODING_AGENT_DIR=str(pi),
             OPENAI_BASE_URL=url,OPENAI_API_KEY=key or 'none',KINDI_PORT=p['port'],KINDI_MODEL_NAME=model,
             KINDI_CTX=str(ctx),KINDI_API_KEY=key,PATH=os.pathsep.join([str(home/'venv/bin'),str(Path.home()/'.local/bin'),os.environ['PATH']]))
    env.pop('TMUX',None)
    print('Opening',model,'on',url,flush=True)
    sp.run(cmd,cwd=home,env=env,check=True)


def update_action(p):
    upgrade_dialog(p)

def card_update(parent,p,latest):
    if available(p,latest):
        btn(parent,'Update',lambda:update_action(p),TEAL,WHITE).pack(side='left')


def snapshot():
    gs,w=inventory()
    try:
        ps=instances()
        for p in ps:
            p['ok']=bool((p['managed'] or p['name']=='kindi') and p['bind'] in ('127.0.0.1','0.0.0.0') and p['port'] and p['state']=='running' and ready(p))
        annotate(ps)
        return gs,ps,w,True
    except Exception as e: return gs,[],w+'   Docker unavailable. '+str(e)[:280],False

def background(w,fn,done):
    results=queue.Queue()
    def worker():
        try:results.put(fn())
        except Exception as exc:results.put(exc)
    def finish():
        try:value=results.get_nowait()
        except queue.Empty:w.after(125,finish);return
        done(value)
    threading.Thread(target=worker,daemon=True).start()
    finish()

def backup_settings(app,callback=None):
    obj=preferences()
    w=tk.Toplevel(app.r,bg=BG)
    w.title('Backup settings')
    w.transient(app.r)
    header=panel(w,INK,padx=18,pady=13);header.pack(fill='x')
    label(header,'Backup settings',15,WHITE,True).pack(anchor='w')
    f=panel(w,padx=18,pady=12);f.pack(fill='both',expand=True,padx=12,pady=10)
    folder=tk.StringVar(w,obj['root'])
    remote=tk.BooleanVar(w,(obj['locations'][obj['root']] or {}).get('fs') in NETWORK_TYPES)
    keep=tk.StringVar(w,str(obj['keep']));reserve=tk.StringVar(w,str(obj['reserve']))
    cleanup=tk.BooleanVar(w,obj['cleanup']);reuse=tk.BooleanVar(w,obj['reuse'])
    label(f,'Default destination',11,INK,True).pack(anchor='w')
    row=panel(f);row.pack(fill='x',pady=6)
    dropdown=ttk.Combobox(row,textvariable=folder,values=list(obj['locations']),width=52)
    dropdown.pack(side='left',fill='x',expand=True)
    def remember(event=None):
        remote.set((obj['locations'].get(folder.get()) or {}).get('fs') in NETWORK_TYPES)
    dropdown.bind('<<ComboboxSelected>>',remember)
    def browse():
        d=filedialog.askdirectory(parent=w,title='Choose a private backup directory',mustexist=True)
        if d:folder.set(d)
    btn(row,'Browse…',browse).pack(side='left',padx=(6,0))
    tk.Checkbutton(f,bg=WHITE,text='Require a mounted NAS / network share',variable=remote).pack(anchor='w')
    label(f,'For a NAS, mount SMB or NFS in Ubuntu first. Select a private folder such as /mnt/nas/Kindi. Backups contain API keys. Anyone with read access can see them.',9,MUTED,wraplength=535).pack(anchor='w',pady=4)
    def defaults():
        folder.set(str(DEFAULT_ROOT));remote.set(False)
    row=panel(f);row.pack(fill='x',pady=5)
    btn(row,'Use local default',defaults).pack(side='left')
    status=label(f,'Changing the destination leaves earlier backups in place.',9,MUTED,wraplength=550)
    status.pack(anchor='w',pady=6)
    ttk.Separator(f).pack(fill='x',pady=6)
    label(f,'Storage and retention',11,INK,True).pack(anchor='w')
    for caption,var,lo,hi in [('Copies per instance at this location',keep,1,100),('Minimum free space after backup (GiB)',reserve,0,1000000)]:
        line=panel(f);line.pack(fill='x',pady=4)
        label(line,caption).pack(side='left')
        ttk.Spinbox(line,from_=lo,to=hi,textvariable=var,width=9).pack(side='right')
    tk.Checkbutton(f,bg=WHITE,text='Remove older unprotected backups after success',variable=cleanup).pack(anchor='w')
    tk.Checkbutton(f,bg=WHITE,text='Share identical Docker images when hard links are available',variable=reuse).pack(anchor='w')
    label(f,'Protected copies are kept in addition to the limit. Saving settings never deletes backups.',9,MUTED,wraplength=540).pack(anchor='w',pady=4)
    buttons=panel(w,BG);buttons.pack(fill='x',padx=14,pady=(0,12))
    def check(save):
        params=(folder.get(),remote.get(),keep.get(),reserve.get(),cleanup.get(),reuse.get())
        test.config(state='disabled');apply.config(state='disabled')
        status.config(text='Testing destination…',fg=MUTED)
        def done(value):
            test.config(state='normal');apply.config(state='normal')
            if isinstance(value,Exception):
                status.config(text=str(value),fg=RED);return
            root,info,links,free=value
            msg=f"Write test passed  •  {gib(free)} free  •  Hard links {'supported' if links else 'unavailable'}"
            status.config(text=msg,fg=TEAL)
            if save:
                messagebox.showinfo('Backup settings saved',str(root)+'\n'+msg,parent=w)
                w.destroy()
                if callback:callback()
        background(w,lambda:store_settings(*params) if save else location_test(*params[:2]),done)
    test=btn(row,'Test destination',lambda:check(False));test.pack(side='right')
    apply=btn(buttons,'Save settings',lambda:check(True),TEAL,WHITE);apply.pack(side='right')
    btn(buttons,'Close',w.destroy).pack(side='right',padx=8)

def backup_history(app):
    w=tk.Toplevel(app.r,bg=BG)
    w.title('Backup history and files')
    w.geometry(f'{min(1020,w.winfo_screenwidth()-40)}x{min(640,w.winfo_screenheight()-80)}')
    w.minsize(720,450)
    header=panel(w,INK,padx=18,pady=14);header.pack(fill='x')
    label(header,'Backup history',15,WHITE,True).pack(side='left')
    main=panel(w,BG,padx=16,pady=12);main.pack(fill='both',expand=True)
    row=panel(main,BG);row.pack(fill='x')
    location=tk.StringVar(w,preferences()['root'])
    label(row,'Location',10,INK,True).pack(side='left',padx=(0,10))
    chooser=ttk.Combobox(row,state='readonly',textvariable=location,width=50)
    chooser.pack(side='left',fill='x',expand=True)
    totals=label(main,'',10,MUTED);totals.pack(anchor='w',pady=8)
    box=panel(main);box.pack(fill='both',expand=True)
    cols=('when','server','size','policy','state')
    view=ttk.Treeview(box,columns=cols,show='headings',selectmode='browse')
    for field,title,width in zip(cols,['Date and time','Instance','Full size','Retention','Checksums'],[176,165,100,110,125]):
        view.heading(field,text=title,anchor='w')
        view.column(field,width=width,minwidth=70,stretch=True)
    scroll=ttk.Scrollbar(box,command=view.yview)
    view.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y');view.pack(fill='both',expand=True)
    line=panel(main,BG);line.pack(fill='x',pady=(10,2))
    status=label(main,'',10,MUTED,wraplength=670)
    status.pack(anchor='w',pady=8)
    label(main,'Full size includes shared image data. Verification reads all three files. Copies leave the original in place.',9,MUTED,wraplength=670).pack(anchor='w')
    records={};checks={};buttons=[];busy=[False]
    def lock(flag):
        busy[0]=flag
        chooser.config(state='disabled' if flag else 'readonly')
        for b in buttons:b.config(state='disabled' if flag else 'normal')
    def refresh(msg='',reset=False):
        if busy[0]:return
        obj=preferences()
        if reset:location.set(obj['root'])
        chooser.config(values=list(obj['locations']))
        root=Path(location.get())
        selected=view.selection()
        prior=records[selected[0]][0] if selected and selected[0] in records else None
        records.clear()
        for item in view.get_children():view.delete(item)
        totals.config(text='Reading backup folders…')
        status.config(text='',fg=MUTED)
        lock(True)
        def done(result):
            lock(False)
            if isinstance(result,Exception):
                status.config(text=str(result),fg=RED);totals.config(text='Location unavailable');return
            rows,free=result
            for path,m,pinned in rows:
                when=time.strftime('%Y-%m-%d  %H:%M:%S',time.localtime(m['created']/1e9))
                values=(when,path.parent.name,gib(sum(m['sizes'].values())),'Protected' if pinned else 'Standard',checks.get(str(path),'Not checked'))
                item=view.insert('','end',values=values)
                records[item]=(path,m,pinned)
            policy='Keep '+str(obj['keep'])+' per instance' if obj['cleanup'] else 'Cleanup off'
            totals.config(text=f"{len(rows)} backups   •   {gib(free)} free   •   {policy}"+('   •   Default location' if str(root)==obj['root'] else ''))
            status.config(text=msg or ('Select a backup to manage its files.' if rows else 'No completed backups here.'),fg=TEAL if msg else MUTED)
            if records:
                pick=next((i for i,rec in records.items() if rec[0]==prior),next(iter(records)))
                view.selection_set(pick);view.see(pick)
            selection()
        background(w,lambda:history_rows(root),done)
    def selection(event=None):
        if busy[0]:return
        picked=view.selection()
        if not picked or picked[0] not in records:
            for b in actions:b.config(state='disabled')
            return
        path,m,pinned=records[picked[0]]
        for b in actions:b.config(state='normal')
        pin.config(text='Unprotect' if pinned else 'Protect')
        delete.config(state='disabled' if pinned else 'normal')
    def action(mode):
        picked=view.selection()
        if not picked or busy[0]:return
        item=picked[0];path,m,pinned=records[item]
        if mode=='Open':
            sp.Popen(['xdg-open',str(path)]);return
        if mode=='Protect' and pinned:mode='Unprotect'
        if mode=='Delete':
            if pinned or not messagebox.askyesno('Delete this backup?',f'Permanently delete this restore point?\n\n{path}\n\nThe running instance will not be changed.',parent=w,default='no'):return
        def start(target=None):
            if busy[0]:return
            lock(True)
            status.config(text=mode+' in progress. Keep Commander open…',fg=MUTED)
            def done(result):
                lock(False)
                if isinstance(result,Exception):
                    if mode=='Verify':view.set(item,'state','Failed');checks[str(path)]='Failed'
                    status.config(text=str(result),fg=RED);selection();return
                if mode=='Verify':
                    checks[str(path)]='Passed';view.set(item,'state','Passed')
                    status.config(text=result,fg=TEAL);selection()
                else:refresh(result)
            background(w,lambda:manage_snapshot(mode,path,m,target),done)
        if mode!='Copy':start();return
        targets=[x for x in preferences()['locations'] if x!=str(path.parent.parent)]
        if not targets:
            messagebox.showinfo('Add a destination','Save another folder in Backup settings first. You can then select the earlier location in History and copy to the new one.',parent=w);return
        dialog=tk.Toplevel(w,bg=WHITE,padx=16,pady=16);dialog.title('Copy verified backup');dialog.transient(w);dialog.grab_set()
        label(dialog,'Copy to a saved location',12,INK,True).pack(anchor='w')
        dest=tk.StringVar(dialog,targets[0])
        ttk.Combobox(dialog,state='readonly',values=targets,textvariable=dest,width=54).pack(pady=10)
        label(dialog,'Backups contain credentials. Choose a private folder. This copy will not trigger cleanup.',9,RED,wraplength=440).pack(anchor='w')
        def send():
            target=dest.get();dialog.destroy();start(target)
        btn(dialog,'Copy and verify',send,TEAL,WHITE).pack(anchor='e',pady=8)
    actions=[]
    for text,mode in [('Verify','Verify'),('Open folder','Open'),('Copy to…','Copy'),('Protect','Protect'),('Delete','Delete')]:
        b=btn(line,text,lambda mode=mode:action(mode))
        b.pack(side='left',padx=(0,6));actions.append(b)
    pin,delete=actions[-2:]
    delete.config(bg='#fae3dc',fg=RED)
    buttons.extend(actions)
    settings=btn(header,'Settings',lambda:backup_settings(app,lambda:refresh(reset=True)),'#304a60',WHITE)
    settings.pack(side='right')
    reload=btn(row,'Refresh',lambda:refresh());reload.pack(side='right',padx=(6,0))
    buttons.extend([settings,reload])
    chooser.bind('<<ComboboxSelected>>',lambda e:refresh())
    view.bind('<<TreeviewSelect>>',selection)
    view.bind('<Double-1>',lambda e:action('Open'))
    refresh()

class Monitor:
    """One disposable read-only probe. Never signal a user operation."""
    def __init__(self,argv=None,limit=20):
        self.limit=limit
        self.argv=argv or [sys.executable,SCRIPT,'--snapshot']
        self.proc=None
        self.pending=[]
    def start(self):
        if self.proc is not None:return
        self.pending=[p for p in self.pending if p.poll() is None]
        if self.pending:raise RuntimeError('Waiting for previous inspection to exit.')
        self.proc=sp.Popen(self.argv,stdout=sp.PIPE,stderr=sp.DEVNULL,stdin=sp.DEVNULL,start_new_session=True)
        self.started=time.monotonic()
        self.buf=bytearray()
        try:os.set_blocking(self.proc.stdout.fileno(),False)
        except Exception:
            self.cancel()
            raise
    def cancel(self):
        p,self.proc=self.proc,None
        if p is None:return
        try:
            if p.poll() is None:
                try:os.killpg(p.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                self.pending.append(p)
        finally:p.stdout.close()
    def read(self):
        p=self.proc
        if p is None:return
        try:
            # Bound work per tick even if a helper writes unexpected data.
            for _ in range(16):
                try:data=os.read(p.stdout.fileno(),65536)
                except BlockingIOError:break
                if not data:
                    if p.poll() is None:break
                    if p.returncode:raise RuntimeError('Inspection failed (exit '+str(p.returncode)+').')
                    result=json.loads(self.buf)
                    if not isinstance(result,list) or len(result)!=4:raise ValueError('Invalid inspection result.')
                    self.cancel()
                    return result
                self.buf.extend(data)
                if len(self.buf)>4194304:raise ValueError('Inspection result too large.')
            if time.monotonic()-self.started>=self.limit:
                raise TimeoutError('GPU or Docker inspection exceeded the time limit.')
        except Exception:
            self.cancel()
            raise

def watch_ui(heartbeat,finished):
    """Capture locations only, never frame data or API keys."""
    reported=False
    while not finished.wait(5):
        lag=time.monotonic()-heartbeat[0]
        if lag<15:
            reported=False
        elif not reported:
            reported=True
            frame=sys._current_frames().get(threading.main_thread().ident)
            sites=[]
            while frame and len(sites)<12:
                sites.append(f'{Path(frame.f_code.co_filename).name} {frame.f_code.co_name} line {frame.f_lineno}')
                frame=frame.f_back
            record('UI heartbeat delayed '+str(int(lag))+' seconds. '+ ' / '.join(sites))

def paint_gpu(widgets,g):
    line,bar=widgets
    u,t=g['used'],g['total']
    mem=f'{u:,} / {t:,} MiB' if t and u is not None else 'VRAM —'
    line.config(text=mem+'     Load '+metric(g['load'],'%')+'     '+metric(g['temp'],'°C'))
    if t and u:
        bar.config(bg=TEAL if u/t<.9 else '#d77b21')
        bar.place(relwidth=min(1,u/t),relheight=1)
    else:bar.place_forget()


# Planner and published container IDs are separate upstream interfaces.
BUNDLED = MODELS + ['bonsai-27b','bonsai25-27b','nemotron-e4b','lightning-30b','nanbeige-33b','minicpm5-2b','lfm3-1.7b']
PLAN_IDS = '2b 4b 9b 27b nemotron lightning nanbeige flashnext a3b ornith qwen4 qwen4tf dsv41'.split()


def slug_for(value):
    return re.sub('[^A-Za-z0-9_-]','-',value)[:40]


def valid_id(value):
    return isinstance(value,str) and bool(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}',value))


def image_models():
    local()
    text=run('docker','run','--rm','--network=none','--pull=never',IMAGE,'models','--json',timeout=40)
    values=json.loads(text)
    ids=[item['id'] for item in values if isinstance(item,dict) and valid_id(item.get('id'))]
    if not ids:raise ValueError('Empty image catalog')
    return ids


def catalog_keys(text):
    # Read only literal IDs. Never import or evaluate downloaded Python.
    block=re.search(r'(?ms)^MODELS\s*=\s*\{(.*?)^\}',text)
    if not block:return []
    return [key for key in re.findall(r"""(?m)^\s{1,8}["']([^"']+)["']\s*:""",block[1]) if valid_id(key)]


def fill_models(window,box,notice,planner=False):
    results=queue.Queue()
    def discover():
        found=[]
        sources=[]
        try:
            tag=latest_release(raw=True)
            if re.fullmatch(r'v?\d+\.\d+\.\d+',tag):
                file='place' if planner else 'catalog'
                text=run('curl','-q','-fsSL','--proto','=https','--proto-redir','=https','--max-time','9',
                         '--max-filesize','1048576',f'https://raw.githubusercontent.com/ahtx/kindi/{tag}/kindi/{file}.py')
                found=catalog_keys(text)
                if found:sources.append(tag)
        except Exception:pass
        results.put((found[:],sources[:],False))
        if planner:
            try:
                local()
                help_text=run('docker','run','--rm','--network=none','--pull=never',IMAGE,'plan','--help',timeout=35)
                match=re.search(r'comma separated\s*\(([^)]+)\)',help_text)
                if match:
                    found.extend(x for x in match[1].split() if valid_id(x))
                    sources.append('local planner')
            except Exception:pass
            results.put((found,sources,True))
        else:
            try:
                found.extend(image_models())
                sources.append('local CUDA image')
            except Exception:pass
            results.put((found,sources,True))
    def read():
        try:extra,sources,done=results.get_nowait()
        except queue.Empty:
            window.after(200,read)
            return
        options=list(dict.fromkeys([*(PLAN_IDS if planner else BUNDLED),*extra]))
        if not planner:MODELS[:]=list(dict.fromkeys([*MODELS,*options]))
        elif hasattr(window,'installer_box'):
            window.installer_box.configure(values=list(dict.fromkeys([*options,'bonsai25-27b','inkling','qwen38-27b'])))
        box.configure(values=options)
        notice.config(text=f'{len(options)} model IDs • Included list'+(' + '+' + '.join(sources) if sources else ' (offline fallback)' if done else '')+
                      ('' if done else ' • Checking local image…'))
        if not done:window.after(200,read)
    threading.Thread(target=discover,daemon=True).start()
    window.after(100,read)


def verify_catalog(model):
    if not valid_id(model):raise ValueError('Invalid model ID.')
    if model not in ('bonsai-2b','bonsai-4b','bonsai-9b') and model not in image_models():
        raise ValueError('Selected model is absent from this CUDA image. Try the official installer in Planner.')


def share_check(target,peers,inventory,required):
    if not target.get('managed') or policy(target)!='no' or not target['gpu'].startswith('GPU-') or ',' in target['gpu']:
        raise ValueError('Use Manual start only on the additional single-GPU Commander instance.')
    busy=[x for x in peers if x['id']!=target['id'] and x['state'] in ACTIVE and overlap(target,x)]
    if any(not x.get('managed') or x['gpu']!=target['gpu'] or x['state']!='running' or not x.get('ok') for x in busy):
        raise ValueError('Only ready Commander instances on one confirmed GPU can share.')
    gpu=next((g for g in inventory if g['id']==target['gpu']),None)
    if not gpu or not gpu.get('total') or gpu.get('used') is None:
        raise ValueError('Missing GPU telemetry.')
    free=gpu.get('free')
    if free is None:raise ValueError('Free memory is unavailable. Cannot verify sharing.')
    if required<512 or required+512>free:
        raise ValueError(f'{free} MiB free. Leave 512 MiB beyond the estimated requirement.')
    return free


def shared_start(app,p):
    from tkinter import simpledialog
    free=share_check(p,app.ps,app.gs,512)
    need=simpledialog.askinteger('Manual shared start',f'{free:,} MiB free on the card. Enter expected peak MiB for this model INCLUDING context and caches. Use a solo measurement. No memory limit is enforced.',parent=app.r,minvalue=512,maxvalue=free-512)
    if need is None:return
    if not messagebox.askyesno('Share this GPU?',f"Start {p['name']} alongside {', '.join(conflict(p,app.ps))}? An underestimate can cause out-of-memory errors or interrupt both servers. This applies to this start only.",default='no',parent=app.r):return
    def start():
        with operation_lock():
            current,peers=current_instance(p)
            if current['gpu']!=p['gpu'] or current['state'] not in ('created','exited'):raise ValueError('Instance changed.')
            for other in peers:
                if other['state']=='running' and overlap(current,other):ready(other)
            share_check(current,peers,cards(),need)
            run('docker','start',current['id'],timeout=90)
            record('Manual shared start '+current['name'])
    app.work(start)


def number(value,low=1024,high=65535):
    if not re.fullmatch('[0-9]+',str(value)) or not low<=int(value)<=high:
        raise ValueError(f'Expected a number from {low} to {high}.')
    return str(int(value))


def split_specs(text):
    parts=text.split()
    if not parts:raise ValueError('Add a placement first.')
    seen=set()
    for part in parts:
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*:[0-9A-Za-z,+-]+(@[0-9]+)?',part):
            raise ValueError('Use MODEL:CARDS or MODEL:CARDS@PORT, separated by spaces.')
        cardspec,sep,port=part.split(':')[1].partition('@')
        if sep:number(port)
        for gpu in re.split('[,+]',cardspec.rstrip('+')):
            if not re.fullmatch(r'\d+|GPU-[a-fA-F0-9-]+',gpu) or gpu in seen:
                raise ValueError('Invalid or repeated GPU. A Kindi plan assigns each card once.')
            seen.add(gpu)
    return parts


def group_base(p):
    if not re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,30}',p['name']):raise ValueError('Start with a letter and use 1-31 characters (A-Z, a-z, 0-9, hyphens or underscores).')
    base=Path(p['base']).expanduser()
    if not base.is_absolute() or not re.fullmatch(r'[/a-zA-Z0-9_. -]+',str(base)) or '..' in base.parts:
        raise ValueError('Use an absolute parent folder with simple characters.')
    name='kindi-'+p['name']
    port=number(p['port'])
    route=number(p['route']) if p['route']!='0' else '0'
    if route==port:raise ValueError('Router and server ports must differ.')
    return name,base.resolve()/p['name'],port,route


def plan_args(p,as_json=True):
    name,_,port,route=group_base(p)
    args=['plan','--name',name,'--port-base',port,'--front-port',route]
    if p['mode']=='Placement':
        args+=['--place',*split_specs(p['spec'])]
    elif p['mode']=='Automatic':
        if p['models']:
            if not all(valid_id(m) for m in p['models'].split(',')):raise ValueError('Use comma-separated planner IDs.')
            args+=['--model',p['models']]
        if p['use']:
            if not re.fullmatch(r'\d+(,\d+)*',p['use']):raise ValueError('Use comma-separated GPU numbers.')
            args+=['--use',p['use']]
    else:raise ValueError('Choose Automatic or Placement to use kindi plan.')
    if as_json:args+=['--pick',number(p['pick'],1,9999),'--json']
    return args


def planner_run(p,as_json=True):
    local()
    cmd=['docker','run','--rm','--network=none','--pull=never','--gpus','all',IMAGE,*plan_args(p,as_json)]
    return run(*cmd,timeout=90)


def plan_summary(plan,name,route):
    if plan.get('format')!=1 or not plan.get('servers'):raise ValueError('Unknown or empty plan.')
    ports=set()
    claimed=set()
    names=set()
    lines=[]
    for srv in plan['servers']:
        n=srv['name']
        if not re.fullmatch(re.escape(name)+r'(-[0-9]+|-dsv41)?',n) or n in names or not valid_id(srv['model']):
            raise ValueError('Plan server names must match this new group.')
        names.add(n)
        ids=[srv['main'],*srv['experts']] if srv['engine']=='dsv41' else srv['cards']
        if not ids:raise ValueError('Plan has no GPU assignment.')
        for uid in ids:
            if not re.fullmatch('GPU-[0-9a-fA-F-]+',uid) or uid in claimed:raise ValueError('Duplicate or unknown GPU in plan.')
            claimed.add(uid)
        port=number(srv['port'])
        if port in ports or port==route:raise ValueError('Duplicate port in plan.')
        ports.add(port)
        lines.append(f"{n}   {srv['model']}   port {port}\n    "+' + '.join(ids))
    return '\n'.join(lines),claimed,ports


def install_args(p,path,plan_file=None):
    name,_,port,route=group_base(p)
    args=['--dir',str(path),'--name',name,'--port',port,'--route-port',route]
    if plan_file:args+=['--plan',str(plan_file)]
    elif p['mode']=='Setup number':
        if not re.fullmatch(r'\d+(x\d+)?(,\d+(x\d+)?)*',p['config']):raise ValueError('Use setup numbers such as 4,9 or 2x2.')
        args+=['--config',p['config']]
    elif p['mode']=='Installer':
        if p['model']:
            if not valid_id(p['model']):raise ValueError('Invalid installer model.')
            args+=['--model',p['model']]
        if p['gpu']:
            if not re.fullmatch(r'auto|all|cpu|amd\d*|arc|vulkan|\d+(,\d+)?',p['gpu']):raise ValueError('Invalid GPU selection.')
            args+=['--gpu',p['gpu']]
    else:raise ValueError('Generate a Kindi plan first.')
    if p['ctx']:args+=['--ctx',number(p['ctx'],512,2147483647)]
    if p['threads']:args+=['--threads',number(p['threads'],1,65535)]
    if p['memory']:
        if not re.fullmatch(r'[1-9]\d*[gGmMkK]?',p['memory']):raise ValueError('Use a memory limit such as 8g.')
        args+=['--memory',p['memory']]
    if p['runtime'] not in ('docker','podman','auto'):raise ValueError('Unknown runtime.')
    args+=['--runtime',p['runtime']]
    if p['dflash'] and p['no-dflash']:raise ValueError('Choose one DFlash setting.')
    for flag in ('lan','no-pair','no-dspine','no-dspark','no-mtp','dflash','no-dflash'):
        if p[flag]:args+=['--'+flag]
    return args+['--with-bridge' if p['bridge'] else '--no-bridge']


def fresh_group(p,plan):
    name,path,port,route=group_base(p)
    if path.exists() or path.is_symlink():raise ValueError('Choose a new folder. Existing installs must use Upgrade.')
    local()
    names=run('docker','ps','-a','--format','{{.Names}}').splitlines()
    if any(n==name or n.startswith(name+'-') for n in names):raise ValueError('Existing container name overlaps this group.')
    ports=set() if plan else {port}
    if route!='0':ports.add(route)
    peers=instances()
    reserved_ports={x['port'] for x in peers}
    for instance in peers:
        if instance.get('path') and related(path,Path(instance['path']).resolve()):
            raise ValueError('The new directory overlaps existing instance data.')
    if plan:
        summary,ids,extra=plan_summary(plan,name,route)
        print(summary,flush=True)
        ports.update(extra)
        if not ids.issubset({g['id'] for g in cards()}):raise ValueError('GPU inventory changed.')
        peers=[x for x in peers if overlap({'gpu':','.join(ids)},x)]
    if reserved_ports & ports:
        raise ValueError('A Kindi instance already has that port.')
    if any(x['state'] in ACTIVE or policy(x)=='always' for x in peers):
        raise ValueError('A running or always-start instance may overlap. Use explicit placement on free GPUs.')
    for port in ports:
        with socket.socket() as sock:sock.bind(('0.0.0.0',int(port)))


def advanced(p):
    import shlex
    name,path,_,route=group_base(p)
    with tempfile.TemporaryDirectory() as tmp:
        script=Path(tmp)/'install.sh'
        download_installer(script)
        if p['action']=='Help':
            sp.run(['bash',str(script),'--help'],check=True)
            return
        plan=None
        file=None
        if p['mode'] in ('Automatic','Placement'):
            plan=json.loads(planner_run(p))
            plan_summary(plan,name,route)
            file=Path(tmp)/'plan.json'
            file.write_text(json.dumps(plan))
        args=install_args(p,Path(tmp)/'preview',file)
        print('Official installer preview:',shlex.join(args),flush=True)
        sp.run(['bash',str(script),'--dry-run',*args],check=True)
        if p['action']!='Install':return
        if p['runtime']!='docker':
            raise ValueError('Podman and auto runtime are preview only. Choose Docker to install.')
        if not plan and p['mode']=='Installer' and p['gpu'] in ('arc','vulkan'):
            raise ValueError('Native graphics backends are preview only.')
        if (plan and any(s['engine']=='dsv41' for s in plan['servers'])) or (p['mode']=='Installer' and p['model']=='dsv41'):
            raise ValueError('DeepSeek uses a separate native data directory. Preview only.')
        fresh_group(p,plan)
        real=install_args(p,path,file)
        print('New installer-managed group:',shlex.join(real))
        print('The official installer may build images, install native services, and configure automatic startup. Check GPU, RAM, ports and names. No existing group will be backed up.')
        if input('Type INSTALL to continue: ').strip()!='INSTALL':return
        fresh_group(p,plan)
        path.mkdir(parents=True,mode=0o700,exist_ok=False)
        sp.run(['bash',str(script),*real],check=True)


def planner_window(app):
    w=tk.Toplevel(app.r,bg=WHITE,padx=16,pady=12)
    w.title('Kindi planner and official installer')
    w.transient(app.r)
    label(w,'Plan a new installation',15,INK,True).pack(anchor='w')
    label(w,'Automatic and Placement use your local CUDA image. Official installs are separate from managed instances.',9,MUTED).pack(anchor='w')
    tabs=ttk.Notebook(w)
    tabs.pack(fill='x',pady=6)
    a,b,d=[panel(tabs,padx=12,pady=8) for i in range(3)]
    for f,title in zip([a,b,d],['Models and GPUs','Group and ports','Installer options']):
        tabs.add(f,text=title)
        f.columnconfigure(1,weight=1)
    fields={}
    def field(frame,key,title,default='',choices=None,readonly=False):
        row=frame.grid_size()[1]
        label(frame,title,10).grid(row=row,column=0,sticky='w',padx=(0,10),pady=3)
        v=fields[key]=tk.StringVar(w,default)
        e=ttk.Entry(frame,textvariable=v,width=35) if choices is None else ttk.Combobox(frame,textvariable=v,values=choices,width=32,state='readonly' if readonly else 'normal')
        e.grid(row=row,column=1,sticky='ew')
        return e
    field(a,'mode','Mode','Automatic',['Automatic','Placement','Installer','Setup number'],True)
    box=field(a,'choice','Planner model','9b',PLAN_IDS)
    field(a,'models','Automatic • models (CSV)')
    field(a,'use','Automatic • GPU numbers')
    field(a,'pick','Proposal number','1')
    field(a,'spec','Placement • servers')
    def add_model():
        v=fields['models']
        v.set(','.join(filter(None,[v.get(),fields['choice'].get()])))
        fields['mode'].set('Automatic')
    btn(a,'Add to models',add_model).grid(row=1,column=2,padx=6)
    label(a,'Leave models blank for suggestions. For a split, select two GPUs and add one server.',9,MUTED).grid(row=6,column=0,columnspan=3,sticky='w')
    gpu_list=tk.Listbox(a,selectmode='multiple',exportselection=False,height=3,width=48)
    gpu_list.grid(row=7,column=0,columnspan=2,sticky='ew',pady=4)
    gs=[g for g in app.gs if g.get('selectable')]
    for g in gs:gpu_list.insert('end',f"GPU {g['index']}   {g['name']}   {memory_text(g)}")
    def place():
        indices=[gs[i]['id'] for i in gpu_list.curselection()]
        if not indices:return
        v=fields['spec']
        v.set((v.get()+' '+fields['choice'].get()+':'+','.join(indices)).strip())
        fields['mode'].set('Placement')
        gpu_list.selection_clear(0,'end')
    btn(a,'Add server',place).grid(row=7,column=2,padx=6)
    notice=label(a,'Checking planner IDs…',9,TEAL)
    notice.grid(row=8,column=0,columnspan=3,sticky='w')
    fill_models(w,box,notice,True)
    field(b,'name','Group name','group1')
    field(b,'base','Parent directory',str(BASE))
    def browse():
        loc=filedialog.askdirectory(parent=w)
        if loc:fields['base'].set(loc)
    btn(b,'Browse',browse).grid(row=1,column=2,padx=4)
    field(b,'port','First server port','8110')
    field(b,'route','Router port (0 disables)','8100')
    field(b,'ctx','Context • blank for default')
    field(b,'memory','Container RAM (e.g. 8g)')
    field(b,'threads','CPU threads')
    label(b,'A group uses one new folder and may start multiple services automatically.',9,MUTED).grid(row=7,columnspan=3,sticky='w')
    w.installer_box=field(d,'model','Installer model','',list(dict.fromkeys(PLAN_IDS+['bonsai25-27b','inkling','qwen38-27b'])))
    field(d,'gpu','Installer GPU or CPU','auto',['auto','all','cpu','amd','arc','vulkan']+[g['index'] for g in gs])
    field(d,'config','Setup number (e.g. 4,9)')
    field(d,'runtime','Container runtime','docker',['docker','auto','podman'],True)
    opts=panel(d)
    opts.grid(row=4,columnspan=3,sticky='w')
    for i,k in enumerate(['lan','bridge','no-pair','no-dspine','no-dspark','no-mtp','dflash','no-dflash']):
        fields[k]=tk.BooleanVar(w,False)
        tk.Checkbutton(opts,text={'lan':'LAN + generated key','bridge':'Install Bridge'}.get(k,'--'+k),variable=fields[k],bg=WHITE).grid(row=i//3,column=i%3,sticky='w')
    label(d,'Select Installer or Setup number on the first tab to use the corresponding fields.',9,MUTED).grid(row=5,columnspan=3,sticky='w')
    from tkinter.scrolledtext import ScrolledText
    result=ScrolledText(w,height=7,width=78,bg='#142d40',fg='white',wrap='word',font=('TkFixedFont',10))
    result.pack(fill='both',expand=True,pady=4)
    def show(text):
        result.configure(state='normal')
        result.delete('1.0','end')
        result.insert('end',text)
        result.configure(state='disabled')
    show('Try 27b,2b in Automatic, or 27b:0,1 for one split server in Placement. Use 9b:0@8101 2b:1@8102 for two servers. The planner checks hardware support. Explicit GPU choices can include busy cards.\n\nPreview runs the official installer in dry-run mode. Install repeats the preview before asking for confirmation.')
    busy=[False]
    def action(cmd):
        if busy[0]:return
        p={k:v.get().strip() if isinstance(v,tk.StringVar) else v.get() for k,v in fields.items()}
        p['models']=p['models'].replace(' ','')
        p['use']=p['use'].replace(' ','')
        try:
            if cmd=='Load':
                filename=filedialog.askopenfilename(parent=w,filetypes=[('Kindi plan','*.json')])
                if not filename:return
                if Path(filename).stat().st_size>1048576:raise ValueError('Plan too large.')
                specs=[]
                for srv in json.loads(Path(filename).read_text())['servers']:
                    ids=srv['main']+'+'+','.join(srv['experts']) if srv['engine']=='dsv41' else ','.join(srv['cards'])
                    specs.append(srv['model']+':'+ids+'@'+number(srv['port']))
                fields['spec'].set(' '.join(split_specs(' '.join(specs))))
                fields['mode'].set('Placement')
                tabs.select(a)
                show('Loaded model, card and port selections only. Check group name and router port. Plan recalculates placement.')
                return
            if cmd=='Refresh image':
                terminal('--refresh-image','cuda')
                return
            if cmd in ('Help','Preview','Install'):
                if cmd!='Help':
                    group_base(p)
                    if p['mode'] in ('Automatic','Placement'):plan_args(p)
                    else:install_args(p,'preview')
                terminal('--advanced',json.dumps(dict(p,action=cmd)))
                return
            plan_args(p)
            target=None
            if cmd=='Save plan':
                target=filedialog.asksaveasfilename(parent=w,defaultextension='.json',initialfile='plan.json')
                if not target:return
            busy[0]=True
            show('Querying Kindi…')
            q=queue.Queue()
            def task():
                try:
                    text=planner_run(p,cmd!='Proposals')
                    if cmd!='Proposals':
                        parsed=json.loads(text)
                        name,_,_,route=group_base(p)
                        text=plan_summary(parsed,name,route)[0]
                        if target:
                            with open(target,'x',encoding='utf8') as output:json.dump(parsed,output,indent=2)
                            text+='\nSaved '+target
                    q.put(text)
                except Exception as exc:q.put(str(exc)+'\nIf the image is missing or outdated, choose Refresh image and retry.')
            def done():
                try:msg=q.get_nowait()
                except queue.Empty:w.after(200,done);return
                busy[0]=False
                show(msg)
            threading.Thread(target=task,daemon=True).start()
            w.after(100,done)
        except Exception as exc:show(str(exc))
    actions=panel(w)
    actions.pack(fill='x')
    for cmd in ['Proposals','Plan','Save plan','Load','Refresh image','Help','Preview','Install']:
        btn(actions,cmd,lambda x=cmd:action(x),TEAL if cmd=='Install' else '#e3eef1',WHITE if cmd=='Install' else INK).pack(side='left',padx=2)
    return w


class App:
    def __init__(self,r):
        self.r=r
        r.title(TITLE)
        self.logs_menu()
        record('Commander '+VERSION+' started')
        self.previous_warning=None
        r.geometry(f'{min(1120,r.winfo_screenwidth()-40)}x{min(790,r.winfo_screenheight()-80)}')
        r.minsize(760,540)
        r.configure(bg=BG)
        bar=panel(r,INK,padx=24,pady=17);bar.pack(fill='x')
        label(bar,TITLE,16,WHITE,True).pack(side='left')
        self.add=btn(bar,'+  New instance',self.create,'#64e3c7')
        self.add.pack(side='right')
        self.add.config(state='disabled')
        btn(bar,'Upgrade original install',self.original,'#304a60',WHITE).pack(side='right')
        btn(bar,'Refresh',self.manual_refresh,'#304a60',WHITE).pack(side='right',padx=10)
        self.status=label(r,'Checking graphics hardware and Docker…',10,MUTED,wraplength=720)
        self.status.pack(fill='x',padx=24,pady=(10,2))
        self.release_label=label(r,'',10,TEAL,True)
        self.release_label.pack(anchor='w',padx=24)
        sb=ttk.Scrollbar(r);sb.pack(side='right',fill='y')
        self.c=tk.Canvas(r,bg=BG,highlightthickness=0,yscrollcommand=sb.set)
        self.c.pack(fill='both',expand=True)
        sb.config(command=self.c.yview)
        self.body=panel(self.c,BG,padx=24,pady=8)
        slot=self.c.create_window(0,0,window=self.body,anchor='nw')
        self.c.bind('<Configure>',lambda e:self.c.itemconfig(slot,width=e.width))
        self.body.bind('<Configure>',lambda e:self.c.configure(scrollregion=self.c.bbox('all')))
        for event,n in [('<Button-4>',-1),('<Button-5>',1)]:
            r.bind_all(event,lambda e,n=n:self.c.yview_scroll(n,'units') if self.body.winfo_height()>self.c.winfo_height() else None)
        self.busy=False;self.q=queue.Queue();self.gs=[];self.ps=[]
        self.latest=None;self.checking=False;self.online=False
        self.releases=queue.Queue()
        self.monitor=Monitor()
        self.last_refresh=0
        self.heartbeat=[time.monotonic()]
        self.finished=threading.Event()
        r.protocol('WM_DELETE_WINDOW',self.close)
        r.bind('<Map>',self.resume,add='+')
        threading.Thread(target=watch_ui,args=(self.heartbeat,self.finished),daemon=True).start()
        self.check_release();self.poll();self.timer()
    def logs_menu(self):
        bar=tk.Menu(self.r)
        menu=tk.Menu(bar,tearoff=False)
        menu.add_command(label='View logs…',command=self.logs)
        menu.add_command(label='Copy logs',command=self.quick_copy)
        menu.add_separator()
        menu.add_command(label='Run original installer dry run…',command=self.plan)
        bar.add_cascade(label='Logs',menu=menu)
        backups=tk.Menu(bar,tearoff=False)
        backups.add_command(label='Backup history and files…',command=lambda:backup_history(self))
        backups.add_command(label='Backup settings…',command=lambda:backup_settings(self))
        backups.add_separator()
        backups.add_command(label='Preview original backup and upgrade…',command=self.plan)
        bar.add_cascade(label='Backups',menu=backups)
        bar.add_command(label='Planner',command=lambda:planner_window(self))
        bar.add_command(label='Storage',command=lambda:storage_window(self))
        self.r.config(menu=bar)
    def plan(self):
        if messagebox.askokcancel('Preview original installation','Preview the original kindi container with its existing GPU, model, context, port and network settings? This also checks backup space and previews retention without stopping services or saving a backup.'):
            terminal('--plan','original')
    def quick_copy(self):
        copy_text(self.r,report(self.gs,self.ps,self.latest))
        self.status.config(text='Logs copied. Review for sensitive information before sharing.',fg=TEAL)
    def logs(self,p=None):
        from tkinter.scrolledtext import ScrolledText
        w=tk.Toplevel(self.r,bg=WHITE,padx=16,pady=14)
        w.title('Kindi Commander — Logs')
        w.geometry(f'{min(940,self.r.winfo_screenwidth()-60)}x{min(645,self.r.winfo_screenheight()-90)}')
        row=panel(w);row.pack(fill='x')
        label(row,'Diagnostic logs',14,INK,True).pack(side='left')
        note=label(w,'Review before sharing. Filters can miss secrets. Docker logs may contain prompts.',9,RED,wraplength=690)
        note.pack(anchor='w',pady=7)
        choices={x['name']:x for x in self.ps}
        if p:choices[p['name']]=p
        selected=tk.StringVar(w,p['name'] if p else next(iter(choices),''))
        inc=tk.BooleanVar(w,bool(p))
        options=panel(w);options.pack(fill='x',pady=5)
        box=ScrolledText(w,wrap='word',font=('DejaVu Sans Mono',10),bg='#112638',fg='#edf6fa',padx=10,pady=10)
        box.pack(fill='both',expand=True)
        seq=[0]
        def copy():
            copy_text(self.r,box.get('1.0','end-1c'))
            button.config(text='Copied')
        def reload():
            seq[0]+=1
            key=seq[0]
            button.config(state='disabled',text='Loading…')
            args=(self.gs,self.ps,self.latest,choices.get(selected.get()),inc.get())
            results=queue.Queue()
            def fetch():
                try:results.put(report(*args))
                except Exception as exc:results.put('Log read failed: '+clean(str(exc)))
            def finish():
                if key!=seq[0]:return
                try:data=results.get_nowait()
                except queue.Empty:w.after(90,finish);return
                box.config(state='normal');box.delete('1.0','end');box.insert('1.0',data)
                box.config(state='disabled');box.see('end')
                button.config(state='normal',text='Copy logs')
            threading.Thread(target=fetch,daemon=True).start()
            finish()
        button=btn(row,'Copy logs',copy,TEAL,WHITE);button.pack(side='right')
        btn(row,'Refresh',reload).pack(side='right',padx=8)
        if choices:
            tk.Checkbutton(options,text='Include Docker output for',variable=inc,bg=WHITE,command=reload).pack(side='left')
            chooser=ttk.Combobox(options,values=list(choices),textvariable=selected,state='readonly',width=28)
            chooser.pack(side='left')
            chooser.bind('<<ComboboxSelected>>',lambda e:reload())
        reload()
    def manual_refresh(self):
        if self.monitor.proc is not None and time.monotonic()-self.monitor.started>3:self.monitor.cancel()
        self.check_release()
        self.refresh()
    def check_release(self):
        if self.checking:return
        self.checking=True
        self.release_label.config(text='Checking for Kindi updates…',fg=MUTED)
        results=self.releases
        def task():
            try:results.put(latest_release())
            except Exception as e:
                record('Release check failed: '+str(e));results.put(None)
        threading.Thread(target=task,daemon=True).start()
    def receive_release(self):
        try:self.latest=self.releases.get_nowait()
        except queue.Empty:return
        self.checking=False
        record("Latest stable release: "+str(self.latest))
        self.release_label.config(text='Latest stable Kindi   '+self.latest if self.latest else 'Update check unavailable. Click Refresh to retry.',
            fg=TEAL if self.latest else RED)
        if self.ps:self.draw(self.online)
    def timer(self):
        self.r.after(5000,self.timer)
        if self.r.state()!='iconic':self.refresh()
    def resume(self,event):
        if event.widget is self.r and time.monotonic()-self.last_refresh>4:self.refresh()
    def close(self):
        self.finished.set()
        self.monitor.cancel()
        self.r.destroy()
    def refresh(self):
        if self.busy or self.monitor.proc is not None:return
        try:self.monitor.start()
        except Exception as exc:self.stale(exc)
    def stale(self,exc):
        warning='Status may be stale. Retrying automatically. '+str(exc)[:180]
        if self.previous_warning!=warning:record(warning)
        self.previous_warning=warning
        self.status.config(text=warning,fg=RED)
        self.add.config(state='disabled')
    def work(self,fn):
        if self.busy:return
        self.monitor.cancel()
        self.busy=True
        results=self.q
        def task():
            try:results.put(fn())
            except Exception as e:results.put(e)
        try:threading.Thread(target=task,daemon=True).start()
        except Exception:
            self.busy=False
            raise
    def poll(self):
        self.heartbeat[0]=time.monotonic()
        self.r.after(150,self.poll)
        self.receive_release()
        if self.busy:
            try:result=self.q.get_nowait()
            except queue.Empty:return
            self.busy=False
            if isinstance(result,Exception):
                record('Action failed: '+str(result))
                self.status.config(text=str(result),fg=RED)
                messagebox.showerror('Instance action failed',str(result),parent=self.r)
            self.refresh()
            return
        try:
            result=self.monitor.read()
            if result is None:return
            self.apply_snapshot(result)
        except Exception as exc:
            self.stale(exc)
    def apply_snapshot(self,v):
        self.last_refresh=time.monotonic()
        self.gs,self.ps,w,online=v
        self.online=online
        if w and w!=self.previous_warning:record(w)
        if not w and self.previous_warning:record('Dashboard status recovered.')
        self.previous_warning=w
        self.add.config(state='normal' if online and any(g['selectable'] for g in self.gs) else 'disabled')
        self.status.config(text=w.strip() or f"{socket.gethostname()}   /   Local Docker     •     Updated {time.strftime('%H:%M:%S')}     •     Refreshes every 5 seconds",fg=RED if w.strip() else MUTED)
        self.draw(online)
    def draw(self,online):
        fixed=[{k:v for k,v in g.items() if k not in ('used','load','temp')} for g in self.gs]
        signature=json.dumps([online,self.latest,self.ps,fixed],sort_keys=True)
        if getattr(self,'layout',None)==signature:
            for widgets,g in zip(self.meters,self.gs):paint_gpu(widgets,g)
            return
        self.layout=None
        self.meters=[]
        self.build_cards(online)
        self.layout=signature
    def build_cards(self,online):
        for x in self.body.winfo_children():x.destroy()
        label(self.body,f'Graphics cards   /   {len(self.gs)}',13,INK,True).pack(anchor='w',pady=(3,9))
        grid=panel(self.body,BG);grid.pack(fill='x')
        cols=min(len(self.gs),2)
        for j in range(cols):grid.columnconfigure(j,weight=1,uniform='gpu')
        for j,g in enumerate(self.gs):
            f=panel(grid,padx=15,pady=12)
            f.grid(row=j//cols,column=j%cols,sticky='nsew',padx=(0,8 if j%2==0 and cols==2 else 0),pady=(0,8))
            label(f,'GPU '+g['index']+'    /    '+g['driver']+('    •    Monitor only' if not g['selectable'] else ''),9,TEAL,True).pack(anchor='w')
            label(f,g['name'],12,INK,True,wraplength=315).pack(anchor='w',pady=(3,5))
            line=label(f,'',9,MUTED);line.pack(anchor='w')
            meter=panel(f,'#e1e9ed',height=6);meter.pack(fill='x',pady=8)
            self.meters.append((line,panel(meter,TEAL)))
            paint_gpu(self.meters[-1],g)
            active=[p['name'] for p in self.ps if p['state']=='running' and assigned(g,p)]
            summary=', '.join(active) or ('No confirmed assignment' if online else 'Docker unavailable')
            if g['driver']=='No driver':summary='No kernel driver bound. GPU unavailable for inference.'
            label(f,summary,9,RED if g['driver']=='No driver' else MUTED,wraplength=310).pack(anchor='w')
        if not self.gs:label(self.body,'No graphics adapters detected.',10,MUTED).pack(anchor='w')
        label(self.body,f'Kindi instances   /   {len(self.ps)}',13,INK,True).pack(anchor='w',pady=(13,8))
        if not self.ps:label(self.body,'Choose + New instance to install your first model.' if online else 'Check docker ps from your Ubuntu user account.',11,MUTED).pack(anchor='w')
        for p in sorted(self.ps,key=lambda x:x['name']):
            f=panel(self.body,padx=15,pady=11);f.pack(fill='x',pady=(0,7))
            controls=panel(f);controls.pack(side='right')
            state=p['state'];active=state in ('running','restarting')
            title=('Ready '+p.get('version','')) if p.get('ok') else 'Starting / unready' if active and p['managed'] else state.capitalize()
            if available(p,self.latest):title=p['installed']+' → '+self.latest+'   •   '+state.capitalize() if not p.get('ok') else p['installed']+' → '+self.latest+'   •   Ready'
            label(controls,title,10,TEAL if p.get('ok') else MUTED,True).pack(anchor='e')
            line=panel(controls);line.pack(pady=(6,0))
            card_update(line,p,self.latest)
            btn(line,'Details',lambda p=p:self.details(p)).pack(side='left',padx=5)
            action=btn(line,'Stop' if active else 'Start',lambda p=p:self.change(p), '#fbe9e2' if active else TEAL, RED if active else WHITE)
            action.pack(side='right')
            if state not in ('running','restarting','exited','created'):action.config(state='disabled')
            gpu=next((g['name'] for g in self.gs if assigned(g,p) and ',' not in p['gpu']),p['gpu'])
            try:
                guard(p,self.ps)
                startup_text=POLICIES[policy(p)]
                tint=MUTED
            except ValueError:
                startup_text='Check startup settings: '+policy(p)
                tint=RED
            label(f,startup_text,9,tint).pack(anchor='w')
            label(f,p['name']+('' if p['managed'] else '   •   Existing'),11,INK,True,wraplength=460).pack(anchor='w')
            label(f,f"{p['model']}    /    {gpu}",10,MUTED,wraplength=460).pack(anchor='w')
            label(f,('LAN' if p['bind']=='0.0.0.0' else p['bind'])+'  '+(':'+p['port'] if p['port'] else 'Port unknown')+'     •     '+context_caption(p),9,MUTED,wraplength=455).pack(anchor='w')
    def change(self,p):
        if self.busy:
            self.status.config(text='An instance action is already running. Please wait.',fg=MUTED);return
        stop=p['state'] in ('running','restarting')
        if not stop and p['managed'] and not any(g['id']==p['gpu'] for g in self.gs):
            messagebox.showerror('Missing GPU','The assigned card is unavailable.');return
        other=[] if stop else conflict(p,self.ps)
        msg=('Stop ' if stop else 'Start ')+p['name']+'?'
        if not p['managed']:msg+='\nExisting container. Verify its configuration in Details.'
        if other and p['managed'] and policy(p)=='no':
            try:shared_start(self,p)
            except Exception as exc:messagebox.showerror('Cannot share GPU',str(exc),parent=self.r)
            return
        if other:
            messagebox.showwarning('GPU busy','To attempt a shared start set the additional instance to Manual start only in Details. Otherwise stop or check: '+', '.join(other));return
        if stop and policy(p)=='always':msg+='\nAlways start is enabled. Docker can start this instance again on reboot.'
        if (stop or not p['managed']) and not messagebox.askyesno('Confirm',msg):return
        def task():
            operation=('Stop ' if stop else 'Start ')+p['name']
            record(operation)
            with operation_lock():
                current,ps=current_instance(p)
                if not stop:guard(current,ps,True)
                run('docker','stop' if stop else 'start',p['id'],timeout=90)
            record(operation+' succeeded')
            return None
        self.status.config(text=msg[:-1]+' …')
        self.work(task)
    def details(self,p):
        w=tk.Toplevel(self.r,bg=WHITE,padx=20,pady=20);w.title('Instance details')
        label(w,p['name'],14,INK,True).pack(anchor='w')
        url='http://127.0.0.1:'+p['port']+'/v1' if p['managed'] else ''
        for k in ['image','gpu','model','ctx','bind','port','path','state']:
            label(w,k.upper()+'     '+str(p[k] or 'Unknown'),10,MUTED,wraplength=520).pack(anchor='w',pady=4)
        if self.latest:label(w,'Latest stable Kindi   '+self.latest,10,TEAL).pack(anchor='w')
        if not p.get('version'):label(w,'Installed Kindi   '+p.get('installed','Unknown. Start to check.'),10,MUTED).pack(anchor='w')
        if p.get('version'):label(w,'Kindi '+p['version']+'   /   Active context '+p['actual'],10,TEAL).pack(anchor='w')
        if url:label(w,url,11,TEAL).pack(anchor='w',pady=8)
        if not p.get('compose') and (p['managed'] or p['name']=='kindi'):startup_controls(self,w,p)
        if p['bind']==LAN:key_controls(self.r,w,p)
        row=panel(w);row.pack(anchor='w',pady=10)
        if p['managed'] or p['name']=='kindi':
            btn(w,'Back up now',lambda:terminal('--backup',p['id']),TEAL,WHITE).pack(anchor='w',pady=6)
        if can_adjust(p):
            btn(w,'Adjust context',lambda:adjust_dialog(w,p,self.gs),TEAL,WHITE).pack(anchor='w',pady=5)
            if p.get('actual') and str(p['ctx'])==str(CTX_LIMIT):
                label(w,'Fitted at maximum request: '+p['actual']+' tokens this run',9,TEAL).pack(anchor='w')
        btn(row,'View logs',lambda:self.logs(p)).pack(side='left')
        if url:
            def copy():
                self.r.clipboard_clear();self.r.clipboard_append(url);b.config(text='Copied')
            b=btn(row,'Copy local URL',copy);b.pack(side='left',padx=8)
            if re.fullmatch(INSTANCE_NAME,p['name']) and (bridge_home(p['name'])/'venv/bin/python').exists():
                btn(row,'Open Bridge',lambda:terminal('--bridge',p['id'])).pack(side='left',padx=4)
            btn(row,'Open folder',lambda:sp.Popen(['xdg-open',p['path']])).pack(side='left')


        footer=panel(w);footer.pack(fill='x',pady=4)
        if can_adjust(p):
            btn(footer,'Upgrade / LAN / Bridge',lambda:update_action(p),TEAL,WHITE).pack(side='left')
        if deletable(p):
            btn(footer,'Delete instance…',lambda:delete_dialog(w,p),'#fbe9e2',RED).pack(side='right',padx=(8,0))

    def original(self):
        target=next((p for p in self.ps if p['name']=='kindi' and not p['managed']),None)
        if target:update_action(target)
        else:messagebox.showinfo('Original installation','No original kindi container found. Use Details on a Commander instance.')
    def create(self):
        gs=[g for g in self.gs if g['selectable']]
        if not gs:return
        w=tk.Toplevel(self.r,bg=WHITE,padx=22,pady=16);w.title('New Kindi instance');w.transient(self.r);w.grab_set()
        label(w,'New instance',16,INK,True).grid(row=0,column=0,columnspan=3,sticky='w')
        label(w,'Official CUDA image   /   One persistent data folder per instance',10,MUTED).grid(row=1,column=0,columnspan=3,sticky='w',pady=(3,12))
        port=next((i for i in range(8093,65536) if str(i) not in [p['port'] for p in self.ps]),8093)
        fields={}
        MODELS[:]=list(dict.fromkeys([*BUNDLED,*MODELS]))
        names=[f"GPU {g['index']}   {g['name']}   ({g['total'] or '—'} MiB)" for g in gs]
        for j,(k,caption,value,values) in enumerate([
          ('model','Model',MODELS[0],MODELS),('gpu','Graphics card',names[0],names),
          ('slug','Instance name','bonsai-2b',None),('base','Parent folder',str(BASE),None),
          ('port','Host port',str(port),None),('ctx','Context window','24576',None)],2):
            label(w,caption).grid(row=j,column=0,sticky='w',pady=7,padx=(0,15))
            if k=='ctx':
                row,get_tokens=context_controls(w)
                row.grid(row=j,column=1,sticky='w')
                continue
            var=fields[k]=tk.StringVar(w,value)
            entry=ttk.Combobox(w,values=values,state='readonly',textvariable=var,width=41) if values else ttk.Entry(w,textvariable=var,width=43)
            entry.grid(row=j,column=1,sticky='ew')
            if k=='model':
                notice=label(w,'Checking model catalog…',9,MUTED)
                notice.grid(row=16,columnspan=3,sticky='w')
                fill_models(w,entry,notice)
            if k=='base':
                def browse():
                    d=filedialog.askdirectory(parent=w)
                    if d:fields['base'].set(d)
                btn(w,'…',browse).grid(row=j,column=2,padx=3)
        def rename(*args):
            if fields['slug'].get() in [slug_for(x) for x in MODELS]:fields['slug'].set(slug_for(fields['model'].get()))
        fields['model'].trace_add('write',rename)
        info=label(w,'',9,TEAL,wraplength=510)
        info.grid(row=8,column=0,columnspan=3,sticky='w')
        def describe(*args):
            g=gs[names.index(fields['gpu'].get())]
            info.config(text=memory_text(g)+'   •   Maximum requests 262,144. Check the active size after startup.')
        fields['gpu'].trace_add('write',describe);describe()
        start=tk.BooleanVar(w,True)
        tk.Checkbutton(w,text='Start and prepare model now if GPU is free',variable=start,bg=WHITE).grid(row=13,column=0,columnspan=3,sticky='w',pady=6)
        label(w,'Startup').grid(row=14,column=0,sticky='w')
        startup,get_policy=startup_box(w,'unless-stopped')
        startup.grid(row=14,column=1,sticky='ew')
        def prepare_share():
            startup.set(POLICIES['no'])
            start.set(False)
            info.config(text='Manual sharing selected. After creation click Start and enter the measured peak memory requirement.')
        btn(w,'Prepare for shared GPU',prepare_share).grid(row=17,columnspan=3,sticky='w',pady=3)
        options=network_options(w,9,LOCAL)
        def submit():
            p={k:v.get().strip() for k,v in fields.items()}
            try:check_instance_name(p['slug'])
            except ValueError as exc:
                messagebox.showerror('Invalid instance name',str(exc),parent=w)
                return
            p.update(options(),policy=get_policy(),gpu=gs[names.index(p['gpu'])]['id'],start=start.get())
            try:
                guard(p,self.ps)
                p['ctx']=get_tokens()
                path=check(p,[g for g in self.gs if g['selectable']],self.ps)
                note='Create stopped because another instance may use this GPU.' if conflict(p,self.ps) or not p['start'] else 'Start and download the model.'
                if not p['start']: note='Create stopped. First Start downloads the model.'
                note+='\nStartup: '+POLICIES[policy(p)]
                note+='\nBridge: '+('Install dedicated workspace' if p['bridge'] else 'Skip')
                if not messagebox.askokcancel('Confirm installation',f"{p['model']} on {fields['gpu'].get()}\n{path}\n{p['bind']}:{p['port']}\nRequested context: {p['ctx']} tokens\n{note}",parent=w):return
                terminal('--install',json.dumps(p))
                w.destroy()
            except Exception as e:messagebox.showerror('Cannot install',str(e),parent=w)
        def open_planner():
            w.destroy()
            planner_window(self)
        btn(w,'Planner / multi-GPU',open_planner).grid(row=15,column=0,columnspan=2,sticky='w',pady=(16,0))
        btn(w,'Open installer in terminal',submit,TEAL,WHITE).grid(row=15,column=0,columnspan=3,sticky='e',pady=(16,0))

def main():
    if sys.argv[1:]==['--snapshot']:
        print(json.dumps(snapshot()))
        return
    if sys.argv[1:2]==['--docker-build']:
        sys.exit(docker_build_entry(sys.argv[2],sys.argv[3:]))
    if sys.argv[1:2]==['--worker']:
        try:
            maintenance(*sys.argv[2:])
        except sp.CalledProcessError as e:
            print('External command failed with exit code',e.returncode)
            sys.exit(e.returncode if 0<e.returncode<256 else 1)
        except Exception as e:
            print(type(e).__name__,str(e))
            sys.exit(1)
        return
    if sys.argv[1:]:
        try:
            mode,value=sys.argv[1:]
            if mode in ('--advanced','--refresh-image','--install','--legacy','--upgrade','--plan','--backup','--context','--delete'):logged_operation(mode,value)
            elif mode=='--bridge' and re.fullmatch('[0-9a-f]{64}',value):
                open_bridge(value)
            elif mode=='--logs' and re.fullmatch('[0-9a-f]{64}',value):
                sp.run(['docker','logs','--tail','250',value])
            else:raise ValueError('Launch kindi-commander without arguments.')
        except Exception as e:print('Error:',e)
        if sys.stdin.isatty():input('\nPress Enter to close.')
    else:
        root=tk.Tk()
        def on_error(kind,error,tb):
            record('GUI error: '+''.join(traceback.format_exception(kind,error,tb)))
            app.status.config(text='Interface error. See Logs for details.',fg=RED)
        root.report_callback_exception=on_error
        app=App(root)
        root.mainloop()

if __name__=='__main__':main()
