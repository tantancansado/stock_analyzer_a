"""La web se publica aunque GitHub falle una vez, y si no, se relanza sola.

El 1-ene-2027 el cálculo salió bien y la publicación no («No artifacts named github-pages»):
la app enseñó los datos del día anterior durante doce horas. El 15-dic, treinta y cuatro.
"""
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

FLUJOS = Path(__file__).resolve().parent.parent / '.github' / 'workflows'


def _pasos(fichero, trabajo):
    return yaml.safe_load((FLUJOS / fichero).read_text())['jobs'][trabajo]['steps']


def _ejecuta(tmp_path, script, **entorno):
    llamadas = tmp_path / 'llamadas'
    gh = tmp_path / 'gh'
    gh.write_text(f'#!/bin/bash\necho "$*" >> "{llamadas}"\n'
                  'if [ "$1" = "api" ] || [ "$2" = "list" ]; then printf %s "$RESPUESTA"; fi\n')
    gh.chmod(0o755)
    env = {**os.environ, 'PATH': f'{tmp_path}:{os.environ["PATH"]}', 'GITHUB_REPOSITORY': 'x/y', 'RUN_URL': 'u', **entorno}
    subprocess.run(['bash', '-e', '-c', re.sub(r'\$\{\{[^}]*\}\}', 'X', script)], check=True, env=env, capture_output=True)
    return llamadas.read_text()


def test_tres_intentos_sin_volver_a_subir():
    pasos = _pasos('pages-deploy.yml', 'deploy')
    intentos = [p for p in pasos if 'deploy-pages' in p.get('uses', '')]
    assert [p['id'] for p in intentos] == ['deployment', 'segundo', 'tercero']
    assert [p.get('if') for p in intentos] == [None, "steps.deployment.outcome == 'failure'", "steps.segundo.outcome == 'failure'"]
    # El último no se perdona: si falla, la ejecución sale en rojo y el vigilante la ve.
    assert [p.get('continue-on-error', False) for p in intentos] == [True, True, False]
    assert sum('upload-pages-artifact' in p.get('uses', '') for p in pasos) == 1


@pytest.mark.parametrize('ultima,relanza', [('failure', True), ('timed_out', True), ('success', False),
                                            ('cancelled', False), ('', False)])
def test_el_vigilante_la_relanza(tmp_path, ultima, relanza):
    paso = next(p for p in _pasos('data-watchdog.yml', 'watchdog') if p.get('name') == 'Si la web no se publicó, relanzarla')
    assert ('workflow run pages-deploy.yml' in _ejecuta(tmp_path, paso['run'], RESPUESTA=ultima)) == relanza


@pytest.mark.parametrize('resultado,abierta,hace', [('failure', '', 'issue create'), ('failure', '9', None),
                                                    ('success', '9', 'issue close 9'), ('success', '', None)])
def test_una_incidencia_y_se_cierra_sola(tmp_path, resultado, abierta, hace):
    paso = next(p for p in _pasos('pages-deploy.yml', 'deploy') if 'revisor:web:publicar' in p.get('run', ''))
    hecho = _ejecuta(tmp_path, paso['run'], RESPUESTA=abierta, RESULTADO=resultado).split('\n')
    otras = [l for l in hecho if l.startswith('issue') and 'issue list' not in l]
    assert (otras[0].startswith(hace) if hace else not otras)
