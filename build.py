"""Portable Debian package builder, standard library only."""
from pathlib import Path
from io import BytesIO
import base64, argparse, os, re, tarfile, zipfile, hashlib, time

parser=argparse.ArgumentParser(description="Build from the Commander source directory.")
parser.add_argument("--release",action="store_true",help="Require the project license.")
parser.add_argument("--maintainer",default=os.environ.get("KINDI_COMMANDER_MAINTAINER"),metavar="NAME <EMAIL>")
args=parser.parse_args()
version=re.search(r"^VERSION='([^']+)'$",Path("commander.py").read_text(encoding="utf-8"),re.M).group(1)
license_path=Path("LICENSE")
if args.release and ( not license_path.is_file() or not license_path.stat().st_size):
    parser.error("Public build requires an approved LICENSE.")
maintainer=args.maintainer or "DGElkton <DGElkton@users.noreply.github.com>"
if not re.fullmatch(r"[^<>\r\n]+ <[^<>\s@]+@[^<>\s@]+>",maintainer) or (args.release and maintainer.lower().endswith(".invalid>")):
    parser.error("Expected a valid maintainer: NAME <EMAIL>. Public releases need a real public contact.")
out=Path('outputs')
out.mkdir(exist_ok=True)
def read(name):return Path(name).read_text(encoding='utf-8').encode()
desktop=b"""[Desktop Entry]
Type=Application
Name=Kindi Commander
Comment=Manage local Kindi inference servers and monitor GPUs
Exec=/usr/bin/kindi-commander
Icon=kindi-commander
Terminal=false
Categories=System;Monitor;
Keywords=GPU;Kindi;Bonsai;Docker;
"""
icon=b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64"><rect width="64" height="64" rx="14" fill="#152c42"/><path d="M17 14v36m30-36L23 33l24 17" stroke="#64e3c7" stroke-width="7" fill="none"/><circle cx="47" cy="32" r="5" fill="white"/></svg>"""
data={'usr/bin/kindi-commander-setup':read('setup_host.py'),'usr/bin/kindi-commander':read('commander.py'),'usr/share/applications/kindi-commander.desktop':desktop,
'usr/share/icons/hicolor/scalable/apps/kindi-commander.svg':icon,'usr/share/doc/kindi-commander/README.md':read('README.md'),
'usr/share/doc/kindi-commander/CHANGELOG.md':read('CHANGELOG.md')}
if license_path.is_file():data['usr/share/doc/kindi-commander/copyright']=read('LICENSE')
control=f"""Package: kindi-commander
Version: {version}
Architecture: all
Maintainer: {maintainer}
Section: utils
Priority: optional
Depends: ca-certificates, tar, libglib2.0-bin, curl, util-linux, python3 (>= 3.10), python3-tk, python3-venv, tmux, pciutils, xdg-utils, gnome-terminal | x-terminal-emulator
Description: Desktop manager for local Kindi inference containers
 Displays graphics hardware, installs isolated NVIDIA Kindi instances
 and manages Docker lifecycle operations and upgrades.
""".encode("utf-8")
def tar(files):
    buf=BytesIO()
    with tarfile.open(fileobj=buf,mode='w:gz',format=tarfile.GNU_FORMAT) as t:
        directories = {p.as_posix() for name in files for p in Path(name).parents if p != Path('.')}
        for directory in sorted(directories):
            entry = tarfile.TarInfo('./'+directory+'/')
            entry.type = tarfile.DIRTYPE
            entry.mode = 0o755
            entry.mtime = int(time.time())
            t.addfile(entry)
        for name,blob in files.items():
            f=tarfile.TarInfo('./'+name)
            f.mode=0o755 if name.startswith('usr/bin') else 0o644
            f.size=len(blob);f.mtime=int(time.time())
            t.addfile(f,BytesIO(blob))
    return buf.getvalue()
sums=''.join(hashlib.md5(b).hexdigest()+'  '+n+'\n' for n,b in data.items()).encode()
parts={'debian-binary':b'2.0\n','control.tar.gz':tar({'control':control,'md5sums':sums}),'data.tar.gz':tar(data)}
deb=out/f'kindi-commander_{version}_all.deb'
with deb.open('wb') as f:
    f.write(b'!<arch>\n')
    for n,b in parts.items():
        f.write(f"{n+'/':16}{int(time.time()):<12}{0:<6}{0:<6}{'100644':8}{len(b):<10}__".replace('__',chr(96)+'\n').encode())
        f.write(b)
        if len(b)%2:f.write(b'\n')
with deb.open('rb') as f:
    assert f.read(8)==b'!<arch>\n'
    for n in parts:
        h=f.read(60)
        assert h[:16].strip().rstrip(b'/').decode()==n and h[-2:]==bytes([96,10])
        size=int(h[48:58]);b=f.read(size);f.read(size%2)
        if n=='debian-binary':assert b==b'2.0\n'
        else:
            with tarfile.open(fileobj=BytesIO(b)) as t:
                if n.startswith('data'):
                    from tempfile import TemporaryDirectory
                    with TemporaryDirectory() as root:
                        for entry in t.getmembers():
                            dst=Path(root)/entry.name
                            assert dst.parent.is_dir(), entry.name
                            if entry.isdir():
                                assert entry.mode==0o755
                                dst.mkdir()
                            else:
                                assert entry.isfile()
                                with dst.open('xb') as target:
                                    target.write(t.extractfile(entry).read())
                        for k,v in data.items():assert (Path(root)/k).read_bytes()==v
                    for k,v in data.items():assert t.extractfile('./'+k).read()==v
                    script=t.getmember('./usr/bin/kindi-commander')
                    assert script.mode==0o755
                    src=t.extractfile(script).read()
                    assert src.startswith(b'#!/usr/bin/python3\n')
                    compile(src,'kindi-commander','exec')
                else:assert t.extractfile('./control').read()==control
    assert not f.read()
source=out/f'Kindi-Commander-{version}-source.zip'
with zipfile.ZipFile(source,'w',zipfile.ZIP_DEFLATED) as z:
    names=['commander.py','setup_host.py','tests/test_setup.py','tests/test_planner.py','tests/test_app.py','tests/__init__.py','tests/dashboard.py',
           'README.md','build.py','.gitignore','.gitattributes','CHANGELOG.md',
           'CONTRIBUTING.md','SECURITY.md','docs/RELEASE.md','.github/workflows/ubuntu.yml',
           '.github/ISSUE_TEMPLATE/bug.md','.github/ISSUE_TEMPLATE/feature.md']
    if license_path.is_file():names.append('LICENSE')
    for n in names:z.writestr('Kindi-Commander/'+n,read(n))
installer=out/f'install-kindi-commander-{version}.py'
script=read('setup_host.py').decode()
for key,value in [('PAYLOAD',base64.b64encode(deb.read_bytes()).decode()),
                  ('DIGEST',hashlib.sha256(deb.read_bytes()).hexdigest()),('VERSION',version)]:
    assert script.count(key+" = ''")==1
    script=script.replace(key+" = ''",key+' = '+repr(value),1)
compile(script,str(installer),'exec')
installer.write_bytes(script.encode())
sums=''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+chr(10) for p in (deb,source,installer))
(out/'SHA256SUMS').write_bytes(sums.encode())
print(sums)
