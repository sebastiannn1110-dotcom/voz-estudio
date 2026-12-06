from pathlib import Path
import os
import uvicorn

ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
# Project-local configuration only; no search through other repositories.
if (ROOT/'.env').exists():
    for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
        if line.strip() and not line.lstrip().startswith('#') and '=' in line:
            key,value=line.split('=',1)
            if key.strip().replace('_','').isalnum():
                os.environ.setdefault(key.strip(),value.strip().strip('"').strip("'"))
if __name__=='__main__':
    print('ALFRED Voice Studio: http://127.0.0.1:8765')
    print('Token privado: '+str(Path(os.getenv('AVS_DATA_DIR',ROOT/'data'))/'access-token.txt')+' (su valor no se imprime)')
    uvicorn.run('server.app:app',host='127.0.0.1',port=8765,access_log=False)
