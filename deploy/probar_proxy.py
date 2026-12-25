#!/usr/bin/env python3
"""Prueba aislada de Caddy -> web estática/API; sin publicar puertos del host.

Construir antes: docker build --target static -t ppm-proxy-review-web:local web
Ejecutar con acceso a Docker: python3 deploy/probar_proxy.py
API_TEST_IMAGE debe contener Python 3 (por defecto python:3.13-alpine).
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
CADDY = 'caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0'
WEB = os.environ.get('WEB_TEST_IMAGE', 'ppm-proxy-review-web:local')
API = os.environ.get('API_TEST_IMAGE', 'python:3.13-alpine')


def docker(*args, check=True):
    p = subprocess.run(['docker', *args], check=check, text=True, capture_output=True)
    return p.stdout.strip()


def main():
    suffix = uuid.uuid4().hex[:10]
    net = 'ppm-review-net-' + suffix
    names = ['ppm-review-' + suffix + '-' + s for s in ['web', 'api', 'caddy']]
    web, api, caddy = names
    with tempfile.TemporaryDirectory() as temp:
        conf = Path(temp) / 'Caddyfile'
        conf.write_text(ROOT.joinpath('deploy/proxy/ppm.caddy').read_text().replace(
            'ppm.danychavezdev.com {', 'http://ppm.test:8080 {'))
        conf.chmod(0o644)
        docker('network', 'create', '--internal', net)
        try:
            docker('run', '-d', '--name', web, '--network', net, '--network-alias', 'ppm-web',
                   '--read-only', '--tmpfs', '/tmp:rw,noexec,nosuid,size=16m',
                   '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true', WEB)
            code = '''from http.server import BaseHTTPRequestHandler,HTTPServer
import json
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  body=json.dumps({'path':self.path,'host':self.headers.get('Host'),'proto':self.headers.get('X-Forwarded-Proto'),'desde':self.headers.get('X-Forwarded-For')}).encode()
  self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(body)
HTTPServer(('0.0.0.0',8000),H).serve_forever()
'''
            docker('run', '-d', '--name', api, '--network', net, '--network-alias', 'ppm-api',
                   '--entrypoint', 'python', API, '-u', '-c', code)
            docker('run', '-d', '--name', caddy, '--network', net,
                   '--read-only', '--tmpfs', '/tmp:rw,noexec,nosuid,size=16m',
                   '--tmpfs', '/data:rw,noexec,nosuid,size=16m',
                   '--tmpfs', '/config:rw,noexec,nosuid,size=16m',
                   '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
                   '-v', str(conf) + ':/etc/caddy/Caddyfile:ro', CADDY)
            def get(path):
                probe = '''import urllib.request,json,sys,urllib.error
r=urllib.request.Request(sys.argv[1],headers={'Host':'ppm.test:8080','X-Forwarded-For':'203.0.113.9'})
try:
 with urllib.request.urlopen(r,timeout=5) as f: print(json.dumps({'status':f.status,'headers':dict(f.headers),'body':f.read().decode()}))
except urllib.error.HTTPError as f: print(json.dumps({'status':f.code,'headers':dict(f.headers),'body':f.read().decode()}))
'''
                return json.loads(docker('exec', api, 'python', '-c', probe, 'http://' + caddy + ':8080' + path))
            for attempt in range(30):
                try:
                    home = get('/')
                    if home['status'] == 200:
                        break
                except (subprocess.CalledProcessError, ValueError):
                    pass
                time.sleep(.3)
            else:
                raise RuntimeError('La web no quedó lista')
            assert '<html' in home['body'].lower(), home
            assert get('/inicio')['body'] == home['body'], 'SPA fallback'
            assert get('/index.html')['headers'].get('Cache-Control') == 'no-cache'
            assert get('/inicio')['headers'].get('Cache-Control') == 'no-cache', 'la app por cualquier ruta tampoco se guarda'
            assert get('/sw.js')['headers'].get('Cache-Control') == 'no-cache'
            assert get('/assets/no-existe.js')['status'] == 404
            import re
            asset = re.search(r'(?:src|href)="(/assets/[^"?]+\.js)"', home['body']).group(1)   # el primero de código (la fuente de íconos es binaria)
            assert get(asset)['status'] == 200
            assert 'immutable' in get(asset)['headers'].get('Cache-Control', '')
            api_response = json.loads(get('/api/health?prueba=1')['body'])
            # El límite de intentos cuenta por conexión: Caddy pone la verdadera y borra la que invente el navegador
            desde = api_response.pop('desde')
            assert desde and '203.0.113.9' not in desde and ',' not in desde, desde
            assert api_response == {'path': '/health?prueba=1', 'host': 'ppm.test:8080', 'proto': 'http'}, api_response
            # El portero OAuth (Claude en PPM) va a la API sin quitarle nada a la ruta
            well_known = json.loads(get('/.well-known/oauth-protected-resource/api/mcp')['body'])
            assert well_known['path'] == '/.well-known/oauth-protected-resource/api/mcp', well_known
            assert get('/.well-known/otra-cosa')['body'] == home['body'], 'lo demás de .well-known sigue siendo la web'
            assert home['headers'].get('X-Content-Type-Options') == 'nosniff'
            assert home['headers'].get('X-Frame-Options') == 'DENY'
            assert 'camera=()' in home['headers'].get('Permissions-Policy', '')
            for name in names:
                info = json.loads(docker('inspect', name))[0]
                assert not info['HostConfig'].get('PortBindings'), name
            assert json.loads(docker('inspect', web))[0]['Config']['User'] == 'nginx'
            print('OK: SPA, assets/404, caché, API directa/prefijo/query, portero OAuth, cabeceras, usuario sin privilegios y cero puertos publicados.')
        except Exception:
            for name in names:
                print(name, docker('logs', name, check=False))
            raise
        finally:
            for name in names:
                docker('rm', '-f', name, check=False)
            docker('network', 'rm', net, check=False)


if __name__ == '__main__':
    main()
