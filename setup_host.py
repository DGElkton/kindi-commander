#!/usr/bin/python3
"""Ubuntu 24.04 desktop setup. Run as your normal user."""
import argparse, base64, hashlib, os, platform, re, shutil, subprocess as sp, sys, tempfile
from pathlib import Path

PAYLOAD = ''
DIGEST = ''
VERSION = ''
GUIDE = 'https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html'
QUERY = ['--query-gpu=uuid', '--format=csv,noheader']
IMAGE = 'ubuntu:24.04'


def probe(*cmd, timeout=25):
    try:
        p = sp.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def run(*cmd):
    print('+', *cmd, flush=True)
    sp.run(cmd, check=True)


def ask(question):
    return input(question+' [y/N] ').strip().lower() in ('y','yes')


def apt(*packages):
    run('sudo','apt-get','--no-remove','install',*packages)


def unpack():
    data = base64.b64decode(PAYLOAD, validate=True)
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise RuntimeError('Damaged package. Download the installer again.')
    return data


def install_program():
    data = unpack()
    with tempfile.TemporaryDirectory(prefix='kindi-', dir='/tmp') as temp:
        deb = Path(temp)/'kindi-commander.deb'
        deb.write_bytes(data)
        deb.chmod(0o644)
        Path(temp).chmod(0o755)
        for field,value in [('Package','kindi-commander'),('Version',VERSION)]:
            if probe('dpkg-deb','-f',str(deb),field) != value:
                raise RuntimeError('Unexpected package metadata.')
        old = probe('dpkg-query','-W','-f=$'+'{Version}','kindi-commander')
        if old and probe('dpkg','--compare-versions',old,'gt',VERSION) is not None:
            raise RuntimeError('A newer version is present. Use kindi-commander-setup instead.')
        print('Installing Kindi Commander',VERSION,'and required desktop packages.')
        run('sudo','apt-get','update')
        apt(str(deb))


def gpu_ids(output):
    return {s.strip() for s in (output or '').splitlines() if re.fullmatch(r'GPU-[\da-fA-F-]+',s.strip())}


def toolkit():
    if not re.search(r'Candidate:\s+\d',probe('apt-cache','policy','nvidia-container-toolkit') or ''):
        directory = Path('/etc/apt/sources.list.d')
        key = Path('/usr/share/keyrings/kindi-nvidia-container.gpg')
        dest = directory/'kindi-nvidia-container.list'
        for f in [Path('/etc/apt/sources.list'), *directory.glob('*.list'), *directory.glob('*.sources')]:
            if f.exists() and 'libnvidia-container' in f.read_text(errors='replace'):
                raise RuntimeError('Review existing NVIDIA repository before retrying. '+GUIDE)
        if key.exists() or dest.exists():
            raise RuntimeError('Existing toolkit files found. Review '+GUIDE)
        if not ask('Add NVIDIA’s signed stable Container Toolkit repository to APT?'):
            return False
        apt('ca-certificates','curl','gnupg')
        with tempfile.TemporaryDirectory() as folder:
            raw,binary,source = [Path(folder)/x for x in ('key.asc','key.gpg','stable.list')]
            run('curl','-fsSL','--proto','=https','--max-time','60','-o',str(raw),
                'https://nvidia.github.io/libnvidia-container/gpgkey')
            run('gpg','--batch','--dearmor','-o',str(binary),str(raw))
            source.write_text(f'deb [signed-by={key}] https://nvidia.github.io/libnvidia-container/stable/deb/amd64 /\n')
            for src,target in [(binary,key),(source,dest)]:
                run('sudo','install','-m','0644',str(src),str(target))
        run('sudo','apt-get','update')
    apt('nvidia-container-toolkit')
    return True


def docker_ready(repair):
    if os.getenv('DOCKER_HOST') or os.getenv('DOCKER_CONTEXT'):
        print('Docker override detected. Check the local context without DOCKER_HOST and DOCKER_CONTEXT.')
        return None
    if not shutil.which('docker'):
        print('Docker CLI missing.')
        if (Path('/var/run/docker.sock').exists() or shutil.which('dockerd') or
                not repair or not ask('Install Ubuntu’s docker.io package?')):
            return None
        apt('docker.io')
    endpoint = probe('docker','context','inspect','--format','{{.Endpoints.docker.Host}}')
    if not endpoint or not endpoint.startswith('unix://'):
        print('Select a local Docker Unix socket context. Remote hosts are skipped.')
        return None
    standard = endpoint in ('unix:///var/run/docker.sock','unix:///run/docker.sock')
    info = ['docker','info','--format','{{json .SecurityOptions}}']
    security = probe(*info)
    if security is None and standard and repair and probe('systemctl','is-active','docker') != 'active' and ask('Start system Docker?'):
        run('sudo','systemctl','start','docker')
        security = probe(*info)
    if security is None:
        print('Docker unavailable to this account. Check docker info.')
        if standard and repair and Path('/var/run/docker.sock').is_socket() and not os.access('/var/run/docker.sock',os.W_OK):
            import pwd
            user = pwd.getpwuid(os.getuid()).pw_name
            if 'docker' not in (probe('id','-nG',user) or '').split() and ask(
                    f'Grant {user} root-equivalent access through the docker group?'):
                run('sudo','usermod','-aG','docker',user)
            print('If membership changed, sign out of Ubuntu completely and back in.')
        return None
    print('Docker is available to the current user.')
    return standard and 'rootless' not in security and probe('systemctl','is-active','docker') == 'active'


def verify_gpu(host, repair, standard):
    if not probe('docker','image','inspect','--format','{{.Id}}',IMAGE):
        if not repair or not ask('Download Ubuntu 24.04 for a temporary Docker GPU test?'):
            print('GPU test needs a local ubuntu:24.04 image.')
            return False
        run('docker','pull',IMAGE)
    def test():
        return gpu_ids(probe('docker','run','--rm','--pull=never','--network=none','--gpus','all',
                             IMAGE,'nvidia-smi',*QUERY,timeout=90))
    visible = test()
    if visible == host:
        return True
    print(f'Docker sees {len(visible & host)} of {len(host)} host NVIDIA GPUs.')
    if visible or not repair or not standard:
        return False
    if probe('docker','ps','-q') != '':
        print('Runtime changes skipped. Check workloads during a maintenance window.')
        return False
    if not shutil.which('nvidia-ctk'):
        if not ask('Install NVIDIA Container Toolkit?') or not toolkit():
            return False
    if not ask('Update system Docker runtime configuration and restart Docker? This interrupts containers.'):
        return False
    if probe('docker','ps','-q') != '':
        print('Docker workload detected. Configuration skipped.')
        return False
    run('sudo','nvidia-ctk','runtime','configure','--runtime=docker')
    run('sudo','systemctl','restart','docker')
    return test() == host


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='Check only. May run a temporary local GPU test.')
    repair = not parser.parse_args().check
    if sys.platform != 'linux' or os.getuid() == 0:
        raise RuntimeError('Run as your normal Ubuntu desktop user without sudo.')
    release = platform.freedesktop_os_release()
    if (release.get('ID'),release.get('VERSION_ID'),platform.machine()) != ('ubuntu','24.04','x86_64'):
        raise RuntimeError('Automatic setup targets Ubuntu 24.04 x86-64 only.')
    os.environ['LC_ALL'] = 'C.UTF-8'
    if PAYLOAD and repair:
        install_program()
    elif repair:
        run('sudo','apt-get','check')
    if not os.getenv('DISPLAY'):
        print('No graphical display detected. Open Commander from an Ubuntu desktop session.')
    if not shutil.which('pi') and not (Path.home()/'.local/bin/pi').is_file():
        print('Optional Bridge requires the pi agent. Core inference does not require pi.')
    app = Path('/usr/bin/kindi-commander').is_file() and probe('/usr/bin/python3','-c','import tkinter, venv') is not None
    if not app:
        print('Commander or desktop dependencies missing. Run the complete installer.')
    standard = docker_ready(repair)
    host = gpu_ids(probe('nvidia-smi',*QUERY))
    pci = probe('lspci','-Dn') or ''
    count = sum(bool(re.match(r'^\S+\s+03[0-9a-f]{2}:\s+10de:',line,re.I)) for line in pci.splitlines())
    print(f'NVIDIA display adapters on PCI: {count}. Available through driver: {len(host)}.')
    if not host or count > len(host):
        print('Check Software & Updates > Additional Drivers. Existing or mixed GPU drivers are left alone.')
        if repair and count == 1 and not host and not shutil.which('nvidia-smi') and ask(
                'Install Ubuntu’s recommended NVIDIA driver for this single GPU? A reboot may be required.'):
            apt('ubuntu-drivers-common')
            run('sudo','ubuntu-drivers','install')
            print('Reboot before checking again.')
    elif standard is not None and verify_gpu(host,repair,standard) and app:
        print('Commander, Docker and NVIDIA GPU access passed. Open Kindi Commander from Show Apps.')
        return 0
    print('Setup incomplete. Run kindi-commander-setup again after resolving the above issues.')
    print(GUIDE)
    return 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError,sp.SubprocessError,RuntimeError,EOFError,KeyboardInterrupt) as error:
        print('Setup stopped.',error,file=sys.stderr)
        sys.exit(1)
