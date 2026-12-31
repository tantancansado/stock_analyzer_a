"""El trabajo `turno` de daily-analysis.yml: una ejecución por cierre de Wall Street.

GitHub arrancó el cálculo de las 00:17 con 15 y 21 horas de retraso (1 y 2-dic-2026)
y algunos días no lo arranca. Hay avisos de repuesto, y `turno` decide cuál calcula:
el primero tras el cierre; los demás se saltan. Se ejecuta el script de verdad con un
`gh` simulado (y el corte de fecha fijo: macOS no tiene el `date` de GNU).
"""
import os
import subprocess
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent
WORKFLOW = RAIZ / '.github' / 'workflows' / 'daily-analysis.yml'
# Las líneas que calculan el último cierre con la hora real: en los tests se fija `desde`.
SIN_FECHA = ('corte=', '[ "$(date', 'while [ "$(date', 'desde=')


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def _decide(tmp_path, ejecuciones: dict[str, str], evento='schedule', falla_la_lista=False):
    """`ejecuciones`: {id: conclusión de su core-scoring} desde el último cierre."""
    script = _workflow()['jobs']['turno']['steps'][0]['run']
    script = 'desde=2026-12-02T21:00:00Z\n' + '\n'.join(
        linea for linea in script.split('\n') if not linea.startswith(SIN_FECHA))
    gh = tmp_path / 'gh'
    lista = 'exit 1' if falla_la_lista else 'printf %s "$IDS"'
    gh.write_text('#!/bin/bash\n'
                  'if [ "$2" = "list" ]; then ' + lista + '; fi\n'
                  'if [ "$2" = "view" ]; then v="CORE_$3"; printf %s "${!v}"; fi\n')
    gh.chmod(0o755)
    salida = tmp_path / 'salida'
    env = {**os.environ, 'PATH': f'{tmp_path}:{os.environ["PATH"]}', 'EVENTO': evento,
           'GITHUB_OUTPUT': str(salida), 'GITHUB_REPOSITORY': 'x/y', 'GITHUB_RUN_ID': '999',
           'IDS': '\n'.join(ejecuciones), **{f'CORE_{i}': c for i, c in ejecuciones.items()}}
    subprocess.run(['bash', '-c', script], check=True, env=env, capture_output=True)
    return salida.read_text().strip()


def test_sin_calculo_desde_el_cierre_calcula(tmp_path):
    assert _decide(tmp_path, {}) == 'correr=true'


def test_con_un_calculo_bien_se_salta(tmp_path):
    """Mira el core-scoring, no la ejecución entera: el 30-nov falló solo el VCP."""
    assert _decide(tmp_path, {'1': 'success'}) == 'correr=false'


def test_las_que_se_saltaron_no_cuentan(tmp_path):
    assert _decide(tmp_path, {'1': 'skipped', '2': ''}) == 'correr=true'


def test_tras_un_fallo_reintenta_una_vez(tmp_path):
    assert _decide(tmp_path, {'1': 'failure'}) == 'correr=true'


def test_tras_dos_fallos_no_reintenta_solo(tmp_path):
    """Cada intento gasta Claude: dos fallos seguidos piden mirar los logs."""
    assert _decide(tmp_path, {'1': 'failure', '2': 'timed_out'}) == 'correr=false'


def test_a_mano_corre_siempre(tmp_path):
    assert _decide(tmp_path, {'1': 'success'}, evento='workflow_dispatch') == 'correr=true'


def test_si_no_puede_leer_el_historial_calcula(tmp_path):
    """Mejor un cálculo de más que un día sin datos."""
    assert _decide(tmp_path, {}, falla_la_lista=True) == 'correr=true'


def test_todo_el_calculo_depende_del_turno():
    jobs = _workflow()['jobs']
    for nombre in ('vcp-scan', 'core-scoring', 'scanners', 'deploy'):
        needs = jobs[nombre]['needs']
        assert 'turno' in ([needs] if isinstance(needs, str) else needs), nombre
        assert "needs.turno.outputs.correr == 'true'" in jobs[nombre]['if'], nombre


def test_nunca_dos_a_la_vez():
    assert _workflow()['concurrency'] == {'group': 'daily-analysis', 'cancel-in-progress': False}


@pytest.mark.parametrize('cron', ['17 0 * * 2-6', '41 3 * * 2-6', '23 7 * * 2-6', '53 11 * * 2-6'])
def test_los_avisos_son_antes_de_que_abra_wall_street(cron):
    """Todos leen el mismo cierre: el mercado abre a las 13:30-14:30 UTC. De martes a
    sábado (6-dic-2026): el cierre del viernes se calcula el sábado, no el lunes."""
    assert {'cron': cron} in _workflow()[True]['schedule']
    assert int(cron.split()[1]) < 13


def _date_de_gnu() -> bool:
    return subprocess.run(['date', '-u', '-d', '@0'], capture_output=True).returncode == 0


@pytest.mark.skipif(not _date_de_gnu(), reason='hace falta el date de GNU (el de CI)')
@pytest.mark.parametrize('ahora, cierre', [
    ('2026-12-05 00:17', '2026-12-04T21:00:00Z'),   # sábado: el del viernes
    ('2026-12-05 22:30', '2026-12-04T21:00:00Z'),   # sábado noche: sigue siendo el del viernes
    ('2026-12-06 08:53', '2026-12-04T21:00:00Z'),   # domingo
    ('2026-12-07 03:00', '2026-12-04T21:00:00Z'),   # lunes de madrugada
    ('2026-12-08 00:17', '2026-12-07T21:00:00Z'),   # martes: el del lunes
    ('2026-12-08 21:30', '2026-12-08T21:00:00Z'),
])
def test_el_ultimo_cierre_es_de_un_dia_laborable(ahora, cierre):
    """Sin mirar el día de la semana, un aviso que GitHub arranca el sábado por la noche
    o el domingo volvía a calcular el mismo cierre del viernes."""
    script = _workflow()['jobs']['turno']['steps'][0]['run']
    lineas = [l for l in script.split('\n') if l.startswith(SIN_FECHA)]
    dia = ahora.split()[0]
    codigo = '\n'.join(lineas).replace("'today 21:00'", f"'{dia} 21:00'").replace(
        '$(date -u +%s)', f"$(date -u -d '{ahora}' +%s)")
    r = subprocess.run(['bash', '-c', codigo + '\necho "$desde"'], capture_output=True, text=True, check=True)
    assert r.stdout.strip() == cierre


def _aviso_recuperacion(tmp_path, ejecuciones: dict[str, str]):
    paso = next(s for s in _workflow()['jobs']['deploy']['steps'] if s.get('name') == 'Avisar si un reintento lo ha arreglado')
    script = 'desde=2026-12-03T21:00:00Z\n' + '\n'.join(
        linea for linea in paso['run'].split('\n') if not linea.startswith(SIN_FECHA))
    lista = 'printf %s "$IDS"'
    (tmp_path / 'gh').write_text('#!/bin/bash\n'
                                 'if [ "$2" = "list" ]; then ' + lista + '; fi\n'
                                 'if [ "$2" = "view" ]; then v="CORE_$3"; printf %s "${!v}"; fi\n')
    (tmp_path / 'curl').write_text(f'#!/bin/bash\necho enviado > {tmp_path}/telegram\n')
    for f in ('gh', 'curl'):
        (tmp_path / f).chmod(0o755)
    env = {**os.environ, 'PATH': f'{tmp_path}:{os.environ["PATH"]}', 'RUN_ID': '999', 'REPO': 'x/y',
           'TELEGRAM_BOT_TOKEN': 't', 'TELEGRAM_CHAT_ID': 'c',
           'IDS': '\n'.join(ejecuciones), **{f'CORE_{i}': c for i, c in ejecuciones.items()}}
    subprocess.run(['bash', '-c', script], check=True, env=env, capture_output=True)
    return (tmp_path / 'telegram').exists()


def test_tras_un_fallo_el_reintento_que_sale_bien_lo_dice(tmp_path):
    """4-dic-2026: «se ha roto» a las 3:10 y nadie dijo que el de las 07:23 lo arregló."""
    assert _aviso_recuperacion(tmp_path, {'1': 'failure'})


def test_sin_fallo_previo_no_avisa(tmp_path):
    assert not _aviso_recuperacion(tmp_path, {})


@pytest.mark.parametrize('evento,core,enviar', [
    ('workflow_run', 'success', 'true'), ('workflow_run', 'skipped', 'false'), ('workflow_run', '', 'false'),
    ('workflow_run', 'failure', 'false'), ('workflow_dispatch', '', 'true')])
def test_un_solo_correo_por_calculo(tmp_path, evento, core, enviar):
    """31-dic-2026: cuatro correos iguales al día, porque las ejecuciones saltadas también acaban bien."""
    jobs = yaml.safe_load((RAIZ / '.github/workflows/daily-digest.yml').read_text())['jobs']
    assert jobs['digest']['needs'] == 'toca' and jobs['digest']['if'] == "needs.toca.outputs.enviar == 'true'"
    gh = tmp_path / 'gh'
    gh.write_text('#!/bin/bash\nprintf %s "$CORE"\n')
    gh.chmod(0o755)
    salida = tmp_path / 'salida'
    env = {**os.environ, 'PATH': f'{tmp_path}:{os.environ["PATH"]}', 'EVENTO': evento, 'CORE': core,
           'PIPELINE_ID': '1', 'GITHUB_REPOSITORY': 'x/y', 'GITHUB_OUTPUT': str(salida)}
    subprocess.run(['bash', '-e', '-c', jobs['toca']['steps'][0]['run']], check=True, env=env, capture_output=True)
    assert salida.read_text().strip() == f'enviar={enviar}'
