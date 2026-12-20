"""Iniciador independiente para VOZ IA ESTUDIO. No arranca otros productos."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

import psutil

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import run  # Solo configuración local del proyecto. Uvicorn arranca como proceso propio.
DATA=Path(os.getenv('AVS_DATA_DIR',ROOT/'data')).resolve()
HOST='http://127.0.0.1:8765'
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def owner():
    for conn in psutil.net_connections(kind='tcp4'):
        if conn.laddr.port!=8765 or conn.status!='LISTEN':continue
        proc=psutil.Process(conn.pid)
        if (conn.laddr.ip!='127.0.0.1' or Path(proc.cwd()).resolve()!=ROOT or
            len(proc.cmdline())!=2 or Path(proc.cmdline()[1]).name!='run.py' or
            Path(proc.parent().exe()).resolve()!=(ROOT/'.venv/Scripts/python.exe').resolve()):
            raise RuntimeError('El puerto 8765 está ocupado por otro programa. Se ha dejado intacto.')
        return proc
    return None


def call(path,data=None,timeout=12):
    headers={'Content-Type':'application/json'}
    if path!='/health':
        headers['Authorization']='Bearer '+(DATA/'access-token.txt').read_text('utf-8').strip()
    req=urllib.request.Request(HOST+path,None if data is None else json.dumps(data).encode(),headers)
    with OPENER.open(req,timeout=timeout) as response:
        return json.load(response)


def start():
    if not (ROOT/'frontend/dist/index.html').is_file():
        raise RuntimeError('Falta compilar el estudio.')
    if not owner():
        DATA.mkdir(exist_ok=True,parents=True)
        with (DATA/'studio-server.log').open('ab') as logs:
            subprocess.Popen([str(ROOT/'.venv/Scripts/python.exe'),'run.py'],cwd=ROOT,
                             stdin=subprocess.DEVNULL,stdout=logs,stderr=logs,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    for _ in range(100):
        try:
            state=call('/health',timeout=2)
            if state.get('studio_normalizer_version')!='tts-es-4' or not owner():
                raise RuntimeError('El proceso en ejecución no es la versión esperada del estudio.')
            return
        except (urllib.error.URLError,TimeoutError):time.sleep(.35)
    raise RuntimeError('El estudio no respondió. Consulta el registro studio-server.log.')


if __name__=='__main__':
    start()
    if '--solo-servidor' not in sys.argv:
        ticket=call('/api/v1/studio/launch',{})['ticket']
        os.startfile(HOST+'/open-studio/'+ticket+('?audition=true' if '--escucha' in sys.argv else ''))
    print('VOZ IA ESTUDIO disponible en '+HOST)
