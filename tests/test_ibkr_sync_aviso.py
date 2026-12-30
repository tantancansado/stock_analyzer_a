"""Si la sincronización con IBKR falla, se avisa una vez; si vuelve a ir, se cierra el aviso.

Del 18 al 30-dic-2026 falló dos veces al día con «1012 Token has expired» y nadie se
enteró: la cartera de la app se quedó con las posiciones del 17. Generar otro token solo
lo puede hacer el usuario, así que el primer fallo abre incidencia y manda un Telegram, y
los siguientes solo comentan. Se ejecutan los pasos de verdad con `gh` y `curl` simulados.
"""
import os
import re
import subprocess
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
WORKFLOW = RAIZ / '.github' / 'workflows' / 'ibkr-sync.yml'


def _paso(nombre):
    pasos = yaml.safe_load(WORKFLOW.read_text())['jobs']['sync']['steps']
    return next(p for p in pasos if p.get('name') == nombre)


def _ejecuta(tmp_path, nombre, salida_sync='', abierta=''):
    script = re.sub(r'\$\{\{[^}]*\}\}', 'X', _paso(nombre)['run'])
    (tmp_path / 'salida_sync.txt').write_text(salida_sync)
    llamadas = tmp_path / 'llamadas'
    for prog, extra in (('gh', f'if [ "$2" = "list" ]; then printf %s "{abierta}"; fi\n'),
                        ('curl', '')):
        f = tmp_path / prog
        f.write_text(f'#!/bin/bash\necho "{prog} $*" >> "{llamadas}"\n{extra}')
        f.chmod(0o755)
    env = {**os.environ, 'PATH': f'{tmp_path}:{os.environ["PATH"]}',
           'TELEGRAM_BOT_TOKEN': 't', 'TELEGRAM_CHAT_ID': 'c'}
    subprocess.run(['bash', '-e', '-c', script], check=True, env=env, cwd=tmp_path,
                   capture_output=True)
    return llamadas.read_text() if llamadas.exists() else ''


def test_el_primer_fallo_abre_incidencia_y_manda_un_telegram(tmp_path):
    hecho = _ejecuta(tmp_path, 'Si falla, avisar',
                     'IBKR: IBKR rechazó la petición: 1012 Token has expired.\n')
    assert 'gh issue create --label revisor' in hecho
    assert '1012 Token has expired' in hecho
    assert 'generar otro' in hecho
    assert hecho.count('curl ') == 1


def test_con_el_aviso_abierto_solo_comenta(tmp_path):
    hecho = _ejecuta(tmp_path, 'Si falla, avisar',
                     'IBKR: IBKR rechazó la petición: 1012 Token has expired.\n', abierta='70')
    assert 'gh issue comment 70' in hecho
    assert 'issue create' not in hecho
    assert 'curl ' not in hecho


def test_un_fallo_sin_motivo_tambien_avisa(tmp_path):
    hecho = _ejecuta(tmp_path, 'Si falla, avisar', 'Traceback ...\n')
    assert 'gh issue create' in hecho
    assert 'sin decir por qué' in hecho


def test_al_volver_a_ir_cierra_el_aviso(tmp_path):
    hecho = _ejecuta(tmp_path, 'Si vuelve a ir, cerrar el aviso', abierta='70')
    assert 'gh issue close 70' in hecho


def test_el_aviso_depende_de_que_falle_la_sincronizacion():
    assert "steps.sync.outcome == 'failure'" in _paso('Si falla, avisar')['if']
    assert 'pipefail' in _paso('Sincronizar')['run']
