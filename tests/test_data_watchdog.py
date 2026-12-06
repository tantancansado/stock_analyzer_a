"""Watchdog de frescura — la lógica anti-spam y de detección.

El watchdog existe por el incidente del 8-may→3-jul-2026 (value_filtered
congelado 8 semanas sin que nadie lo notara). Estos tests fijan que:
  - detecta health stale / módulos rotos
  - no spamea el mismo problema (el usuario odia el ruido)
  - re-alerta pasadas 24h si el problema sigue
  - avisa cuando cambia el conjunto de problemas
"""
import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import data_freshness_watchdog as wd  # noqa: E402


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _health_de(tmp_path, monkeypatch, generado, ahora):
    from datetime import datetime, timezone
    health = {"generated_at": generado, "modules": {"value_us": {"status": "ok"}}}
    p = tmp_path / "pipeline_health.json"
    p.write_text(json.dumps(health))
    monkeypatch.setattr(wd, "HEALTH_PATH", p)
    monkeypatch.setattr(wd, "_now", lambda: datetime.fromisoformat(ahora).replace(tzinfo=timezone.utc))
    return wd.find_problems()


def test_find_problems_detects_stale_health(tmp_path, monkeypatch):
    # Martes a media mañana con el cálculo del sábado: falta el cierre del lunes.
    problems, health_stale = _health_de(tmp_path, monkeypatch, "2026-12-05T01:30:00Z", "2026-12-08T10:30:00")
    assert health_stale is True
    assert any(x["module"] == "pipeline_health" and x["status"] == "stale" for x in problems)


@pytest.mark.parametrize("generado, ahora, falta", [
    # El lunes, el del sábado (cierre del viernes) es el último que hay: no falta nada.
    ("2026-12-05T01:30:00Z", "2026-12-07T18:30:00", False),
    ("2026-12-05T01:30:00Z", "2026-12-06T10:30:00", False),
    # El sábado a las 06:30 ya tiene que estar el del viernes.
    ("2026-12-04T07:30:00Z", "2026-12-05T06:30:00", True),
    # El martes a las 06:30, el del lunes; antes de las 06:00 aún no se exige.
    ("2026-12-05T01:30:00Z", "2026-12-08T06:30:00", True),
    ("2026-12-05T01:30:00Z", "2026-12-08T05:30:00", False),
])
def test_el_finde_no_es_un_pipeline_parado(tmp_path, monkeypatch, generado, ahora, falta):
    """Desde el 6-dic el cierre del viernes se calcula el sábado. Con «más de 26 horas»
    el lunes habría avisado cada semana de un pipeline parado que no lo estaba."""
    _, health_stale = _health_de(tmp_path, monkeypatch, generado, ahora)
    assert health_stale is falta


def test_find_problems_flags_critical_module(tmp_path, monkeypatch):
    health = {
        "generated_at": _iso(wd._now()),
        "modules": {
            "value_filtered": {"status": "stale", "date": "2026-05-08", "days_ago": 56, "stale_threshold_days": 2},
            "insiders": {"status": "empty", "rows": 1, "min_rows": 5},
            "macro": {"status": "ok"},
        },
    }
    p = tmp_path / "pipeline_health.json"
    p.write_text(json.dumps(health))
    monkeypatch.setattr(wd, "HEALTH_PATH", p)

    problems, health_stale = wd.find_problems()
    assert health_stale is False
    vf = next(x for x in problems if x["module"] == "value_filtered")
    assert vf["critical"] is True          # value_filtered es el motivo de existir
    ins = next(x for x in problems if x["module"] == "insiders")
    assert ins["critical"] is False        # insiders no es crítico
    assert not any(x["module"] == "macro" for x in problems)  # los OK no salen


def test_missing_health_is_critical(tmp_path, monkeypatch):
    monkeypatch.setattr(wd, "HEALTH_PATH", tmp_path / "no_existe.json")
    problems, health_stale = wd.find_problems()
    assert health_stale is True
    assert problems[0]["critical"] is True


def test_no_alert_when_same_problem_recent():
    problems = [{"module": "value_filtered", "status": "stale"}]
    state = {
        "last_signature": wd._signature(problems),
        "last_alert_at": _iso(wd._now() - timedelta(hours=2)),
    }
    assert wd._should_alert(problems, state, force=False) is False


def test_realert_after_24h_same_problem():
    problems = [{"module": "value_filtered", "status": "stale"}]
    state = {
        "last_signature": wd._signature(problems),
        "last_alert_at": _iso(wd._now() - timedelta(hours=25)),
    }
    assert wd._should_alert(problems, state, force=False) is True


def test_alert_when_problem_set_changes():
    old = [{"module": "value_filtered", "status": "stale"}]
    new = [{"module": "value_filtered", "status": "stale"},
           {"module": "cerebro", "status": "missing"}]
    state = {
        "last_signature": wd._signature(old),
        "last_alert_at": _iso(wd._now()),  # recién alertado, pero el set cambió
    }
    assert wd._should_alert(new, state, force=False) is True


def test_force_always_alerts():
    problems = [{"module": "value_filtered", "status": "stale"}]
    state = {"last_signature": wd._signature(problems), "last_alert_at": _iso(wd._now())}
    assert wd._should_alert(problems, state, force=True) is True


def test_sin_credito_reinsiste_antes_de_24h():
    # El 3/4/7-sep el aviso llegó los tres días y aun así pasaron 5 días sin
    # recargar: una vez al día se pierde. sin_credito reinsiste cada
    # REALERT_HOURS_URGENTE (4h), no cada 24h como el resto de problemas.
    problems = [{"module": "claude_saldo", "status": "sin_credito"}]
    state = {
        "last_signature": wd._signature(problems),
        "last_alert_at": _iso(wd._now() - timedelta(hours=5)),
    }
    assert wd._should_alert(problems, state, force=False) is True


def test_sin_credito_no_reinsiste_antes_de_4h():
    problems = [{"module": "claude_saldo", "status": "sin_credito"}]
    state = {
        "last_signature": wd._signature(problems),
        "last_alert_at": _iso(wd._now() - timedelta(hours=2)),
    }
    assert wd._should_alert(problems, state, force=False) is False


def test_bundle_con_sin_credito_hereda_el_umbral_urgente():
    # Si sin_credito viaja en el mismo envío que un problema genérico
    # (insiders stale), el bundle entero reinsiste cada 4h — es un único
    # mensaje, y lo accionable manda el ritmo, no lo que viaja al lado.
    problems = [{"module": "claude_saldo", "status": "sin_credito"},
                {"module": "insiders", "status": "stale"}]
    state = {
        "last_signature": wd._signature(problems),
        "last_alert_at": _iso(wd._now() - timedelta(hours=5)),
    }
    assert wd._should_alert(problems, state, force=False) is True


def test_message_marks_pipeline_down():
    problems = [{"module": "pipeline_health", "status": "stale", "critical": True,
                 "detail": "El pipeline no corre desde hace 3 días"}]
    msg = wd.build_message(problems, health_stale=True)
    assert "PIPELINE CAÍDO" in msg


def test_signature_stable_regardless_of_order():
    a = [{"module": "cerebro", "status": "missing"}, {"module": "value_us", "status": "stale"}]
    b = [{"module": "value_us", "status": "stale"}, {"module": "cerebro", "status": "missing"}]
    assert wd._signature(a) == wd._signature(b)


class TestContratoDeContenido:
    """El health decía «20/20 módulos OK» el día que fallaron NUEVE pasos.

    Comprobaba que el fichero fuera RECIENTE y tuviera filas — un proxy de «el
    paso corrió», no el paso. El 17-sep-2026 `value_opportunities.csv` estaba
    fresco, con 43 filas, y con `entry_readiness` VACÍO en las 43, porque
    `technical_filter` nunca llegó a ejecutarse: el paso anterior era [CRITICAL]
    y abortó el job. Fichero nuevo, contenido a medias, luz verde.

    La columna exigida es siempre la que escribe un paso POSTERIOR al que genera
    el fichero, para que el contrato cubra la cadena y no el primer eslabón.
    """

    def _script(self):
        """El bloque de Python embebido en el workflow, tal cual lo ve el shell."""
        import textwrap
        from pathlib import Path
        yml = (Path(__file__).resolve().parent.parent / '.github' / 'workflows'
               / 'daily-analysis.yml').read_text()
        i = yml.index('COLUMNA_REQUERIDA = {')
        ini = yml.rindex('python3 -c "', 0, i)
        fin = yml.index('\n          "\n', i)
        return textwrap.dedent(yml[yml.index('\n', ini) + 1:fin]).replace('\\"', '"')

    def test_el_script_embebido_compila(self):
        """Va dentro de `python3 -c "..."`, asi que una comilla doble sin
        escapar lo parte a media funcion y el paso muere en CI, no aqui."""
        import re
        import textwrap
        from pathlib import Path
        compile(self._script(), 'health', 'exec')

        # Sobre el YAML CRUDO, no sobre el codigo ya des-escapado: si se mira el
        # des-escapado se encuentran justo las comillas que uno acaba de
        # convertir. (Me pasó al escribir este test.)
        yml = (Path(__file__).resolve().parent.parent / '.github' / 'workflows'
               / 'daily-analysis.yml').read_text()
        i = yml.index('COLUMNA_REQUERIDA = {')
        ini = yml.rindex('python3 -c "', 0, i)
        fin = yml.index('\n          "\n', i)
        crudo = yml[yml.index('\n', ini) + 1:fin]
        crudas = [l.strip() for l in crudo.split('\n') if re.search(r'(?<!\\)"', l)]
        assert not crudas, f'comillas dobles sin escapar: {crudas[:2]}'

    def test_un_csv_fresco_con_la_columna_vacia_no_es_ok(self):
        import csv
        import tempfile
        from pathlib import Path
        ns: dict = {}
        exec(self._script(), ns)
        poblada = ns['_columna_poblada']
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'v.csv'
            with f.open('w', newline='') as fh:
                w = csv.DictWriter(fh, fieldnames=['ticker', 'entry_readiness'])
                w.writeheader()
                w.writerows([{'ticker': 'MCO', 'entry_readiness': ''},
                             {'ticker': 'CBOE', 'entry_readiness': ''}])
            assert poblada(str(f), 'entry_readiness') is False

            with f.open('w', newline='') as fh:
                w = csv.DictWriter(fh, fieldnames=['ticker', 'entry_readiness'])
                w.writeheader()
                w.writerow({'ticker': 'MCO', 'entry_readiness': 'ESPERAR'})
            assert poblada(str(f), 'entry_readiness') is True

    def test_la_columna_exigida_existe_en_el_esquema_de_su_fichero(self):
        """Un vigia que grita sin motivo ensena a ignorarlo.

        En el primer intento puse `value_score` para `fundamental_scores.csv`,
        que no la tiene: habria marcado 'incompleto' todos los dias para
        siempre. Se comprueba contra el ESQUEMA del CSV —sus cabeceras— y no
        contra los valores: hoy `entry_readiness` no esta poblada porque el paso
        fallo, que es justo lo que el contrato existe para detectar.
        """
        import csv
        from pathlib import Path

        import pytest
        ns: dict = {}
        exec(self._script(), ns)
        raiz = Path(__file__).resolve().parent.parent
        rutas = {n: p for n, (p, *_r) in ns['MODULES'].items()}
        # Columnas que NO están en el CSV base porque las escribe un paso
        # posterior, con el módulo que las produce.
        productor = {
            'entry_readiness': 'technical_filter',
            'rr_operativo': 'add_entry_exit_to_opportunities',
        }
        for modulo, col in ns['COLUMNA_REQUERIDA'].items():
            ruta = raiz / rutas[modulo]
            if not ruta.exists():
                continue
            with ruta.open() as fh:
                cabeceras = next(csv.reader(fh), [])
            # Puede ser una lista: la cadena de VALUE la escriben dos pasos.
            for c in (col if isinstance(col, list) else [col]):
                if c in cabeceras:
                    continue
                # No está en el CSV: solo vale si la escribe un paso posterior
                assert c in productor, f'{modulo}: «{c}» no existe en {rutas[modulo]}'
                fuente = (raiz / f'{productor[c]}.py').read_text()
                assert f"'{c}'" in fuente or f'"{c}"' in fuente, \
                    f'{modulo}: nadie escribe «{c}» en {productor[c]}.py'

    def test_la_clave_exigida_existe_en_su_json(self):
        """Lo mismo para los JSON: la clave tiene que estar, aunque venga vacia
        (vacia es precisamente lo que se quiere detectar)."""
        import json
        from pathlib import Path

        ns: dict = {}
        exec(self._script(), ns)
        raiz = Path(__file__).resolve().parent.parent
        rutas = {n: p for n, (p, *_r) in ns['MODULES'].items()}
        for modulo, clave in ns['CLAVE_REQUERIDA'].items():
            ruta = raiz / rutas[modulo]
            if not ruta.exists():
                continue
            try:
                d = json.loads(ruta.read_text())
            except Exception:
                continue
            if isinstance(d, dict):
                assert clave in d, f'{modulo}: «{clave}» no existe en {rutas[modulo]}'

    def test_la_app_conoce_el_estado_nuevo(self):
        """Si el frontend no lo contempla, un 'incompleto' se pinta como si nada."""
        from pathlib import Path
        src = Path(__file__).resolve().parent.parent / 'frontend' / 'src'
        assert "'incompleto'" in (src / 'api' / 'client.ts').read_text()
        assert 'incompleto' in (src / 'components' / 'StaleDataBanner.tsx').read_text()

    def test_un_vacio_sin_motivo_sigue_siendo_un_fallo(self):
        """El escape que acepta el vacío no puede convertirse en un colador.

        `earnings_options` solo mira la cartera: con las 7 posiciones sanas y
        sus earnings a 26 días, 0 snapshots es la respuesta correcta, y el
        17-sep-2026 lo marqué como roto por eso. Pero el permiso vale solo si el
        módulo DICE por qué está vacío. Callarse sigue contando como avería.
        """
        import json
        import tempfile
        from pathlib import Path
        ns: dict = {}
        exec(self._script(), ns)
        motivo = ns['_motivo_del_vacio']
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'earnings_options.json'

            f.write_text(json.dumps({'count': 0, 'snapshots': {}}))
            assert motivo(str(f), 'motivo_vacio') is None, 'vacío mudo = avería'

            f.write_text(json.dumps({
                'count': 0, 'snapshots': {},
                'motivo_vacio': 'ninguna posición tiene earnings dentro de 14d',
            }))
            assert motivo(str(f), 'motivo_vacio')

    def test_solo_los_modulos_declarados_pueden_excusarse(self):
        """Cada excusa es un agujero en el contrato: que estén contadas y que
        cada una apunte a un módulo que existe."""
        ns: dict = {}
        exec(self._script(), ns)
        for modulo in ns['VACIO_EXPLICADO']:
            assert modulo in ns['MODULES'], f'{modulo} no es un módulo'
            assert modulo in ns['CLAVE_REQUERIDA'], (
                f'{modulo} se excusa de un contrato que no tiene')

    def test_el_contrato_puede_exigir_varias_columnas(self):
        """La cadena de VALUE la escriben DOS pasos distintos.

        Con una sola columna se vigilaba medio camino: el 17-sep-2026
        `add_entry_exit` murió y la lista salió sin precio de entrada ni stop,
        pero el fallo se vio porque technical_filter tampoco llegó a correr. Si
        llega a correr uno solo de los dos, el health habría dado luz verde
        con la lista coja.
        """
        import csv
        import tempfile
        from pathlib import Path
        ns: dict = {}
        exec(self._script(), ns)
        poblada = ns['_columna_poblada']
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'v.csv'

            def _escribir(filas, campos):
                with f.open('w', newline='') as fh:
                    w = csv.DictWriter(fh, fieldnames=campos)
                    w.writeheader()
                    w.writerows(filas)

            campos = ['ticker', 'entry_readiness', 'rr_operativo']
            _escribir([{'ticker': 'MCO', 'entry_readiness': 'ESPERAR', 'rr_operativo': '2.1'}], campos)
            assert poblada(str(f), ['entry_readiness', 'rr_operativo']) is True

            # una de las dos vacía: la lista está coja y tiene que cantarlo
            _escribir([{'ticker': 'MCO', 'entry_readiness': 'ESPERAR', 'rr_operativo': ''}], campos)
            assert poblada(str(f), ['entry_readiness', 'rr_operativo']) is False

            # y sigue funcionando con una sola columna, como antes
            assert poblada(str(f), 'entry_readiness') is True

    def test_entry_exit_ya_no_es_un_tapon(self):
        """Era [CRITICAL] sin red y se llevó once pasos por delante."""
        from pathlib import Path
        yml = (Path(__file__).resolve().parent.parent / '.github' / 'workflows'
               / 'daily-analysis.yml').read_text()
        from conftest import bloque_de_codigo
        bloque = bloque_de_codigo(yml, 'Calculate Entry/Exit Prices')
        assert 'continue-on-error: true' in bloque, \
            'un paso que solo AÑADE columnas no puede tumbar a los que generan datos'
        assert '[CRITICAL]' not in bloque.splitlines()[0], \
            'el nombre del paso no puede seguir marcándolo como crítico'


def test_el_health_dice_quien_lo_escribio(tmp_path, monkeypatch):
    """Un health de un portátil no puede pasar por uno del pipeline.

    17-sep-2026: ejecuté el bloque del health en local para probar un cambio,
    se coló en un commit con `git add -A`, y el watchdog mandó a Telegram un
    aviso fechado a las 22:10 como si el pipeline hubiera corrido entonces. El
    contenido era correcto —describía bien los ficheros— pero la procedencia
    no, y un aviso sin procedencia es un rumor.
    """
    import data_freshness_watchdog as wd
    p = tmp_path / 'pipeline_health.json'
    p.write_text(json.dumps({
        'origen': 'local', 'generated_at': _iso(wd._now()),
        'ok_count': 21, 'total': 21, 'modules': {},
    }))
    monkeypatch.setattr(wd, 'HEALTH_PATH', p)
    problemas, _ = wd.find_problems()
    assert any(x['status'] == 'origen_local' for x in problemas)


def test_un_health_de_ci_no_levanta_ese_aviso(tmp_path, monkeypatch):
    import data_freshness_watchdog as wd
    p = tmp_path / 'pipeline_health.json'
    p.write_text(json.dumps({
        'origen': 'github-actions', 'run_id': '123', 'generated_at': _iso(wd._now()),
        'ok_count': 21, 'total': 21, 'modules': {},
    }))
    monkeypatch.setattr(wd, 'HEALTH_PATH', p)
    problemas, _ = wd.find_problems()
    assert not any(x['status'] == 'origen_local' for x in problemas)

    def test_no_se_vigila_lo_que_no_se_publica_a_proposito(self):
        """`portfolio_strategies.json` está en .gitignore por privacidad: lleva
        la cartera real y el repo puede ser público. El paso corre y escribe el
        fichero en CI, pero nunca llega al repo, así que pedirle al health que
        lo encuentre era garantizar un rojo eterno — y lo estuvo dando en el
        mensaje de Telegram durante días.
        """
        from pathlib import Path
        raiz = Path(__file__).resolve().parent.parent
        ignorados = {l.strip() for l in (raiz / '.gitignore').read_text().split('\n')
                     if l.strip() and not l.startswith('#')}
        ns: dict = {}
        exec(self._script(), ns)
        for modulo, (ruta, *_r) in ns['MODULES'].items():
            assert ruta not in ignorados, (
                f'{modulo} vigila «{ruta}», que está en .gitignore: no puede '
                f'llegar nunca al repo y el aviso será permanente')


def test_los_avisos_no_criticos_no_van_a_telegram():
    import data_freshness_watchdog as w
    leve = [{"module": "x:excluidos", "status": "pick_bueno_fuera", "critical": False, "detail": ""}]
    grave = leve + [{"module": "claude_saldo", "status": "sin_credito", "critical": True, "detail": ""}]
    assert not w._merece_telegram(leve, health_stale=False)
    assert w._merece_telegram(grave, health_stale=False)
    assert w._merece_telegram(leve, health_stale=True)


class TestMercadosApagados:
    """Europa y Global se apagan con MERCADOS_FUERA_DE_EEUU (8-nov-2026). Apagados, sus
    ficheros no están y no es un fallo: el control de salud no puede darlos por
    perdidos. Encendidos, se vigilan igual que antes."""

    _script = TestContratoDeContenido._script

    @pytest.mark.parametrize('estado,vigilados', [('off', False), ('on', True)])
    def test_solo_se_vigila_lo_encendido(self, monkeypatch, estado, vigilados):
        monkeypatch.setenv('MERCADOS_FUERA_DE_EEUU', estado)
        ns: dict = {}
        exec(self._script(), ns)
        for modulo in ('value_eu', 'value_eu_filt', 'value_global'):
            assert (modulo in ns['MODULES']) is vigilados
        assert ('value_eu' in ns['COLUMNA_REQUERIDA']) is vigilados
        assert 'value_us' in ns['MODULES']

    def test_el_workflow_lo_trae_apagado_y_condiciona_los_cuatro_pasos(self):
        import yaml
        from pathlib import Path
        wf = yaml.safe_load((Path(__file__).resolve().parent.parent / '.github/workflows/daily-analysis.yml').read_text())
        assert wf['env']['MERCADOS_FUERA_DE_EEUU'] in ('on', 'off')
        condicionados = {s['name'] for j in wf['jobs'].values() for s in j.get('steps', [])
                         if s.get('if') == "env.MERCADOS_FUERA_DE_EEUU == 'on'"}
        assert condicionados == {'European Insider Scanner', 'European Value Scanner',
                                 'Global Market Scanner (BR/KR/JP/HK)', 'AI Filter European Value'}


class TestEstudioDeNoticias:
    """Que el estudio de por qué ha caído falle tiene que llegar por Telegram: entre
    el 4 y el 9-nov-2026 ocho veredictos se perdieron sin que nadie se enterara."""

    def _docs(self, tmp_path, monkeypatch, filas, cache):
        import csv as _csv
        monkeypatch.setattr(wd, 'DOCS', tmp_path)
        with open(tmp_path / 'value_opportunities_filtered.csv', 'w', newline='') as f:
            w = _csv.DictWriter(f, fieldnames=['ticker', 'value_grupo', 'value_falta'])
            w.writeheader()
            w.writerows(filas)
        (tmp_path / 'why_cheap_cache.json').write_text(json.dumps(cache))

    def test_avisa_de_una_prioridad_sin_estudio(self, tmp_path, monkeypatch):
        from value_bands import FALTA_ESTUDIO
        self._docs(tmp_path, monkeypatch,
                   [{'ticker': 'INTU', 'value_grupo': 'OBSERVAR', 'value_falta': FALTA_ESTUDIO},
                    {'ticker': 'BRO', 'value_grupo': 'PRIORIDAD', 'value_falta': ''}], {})
        p = wd._estudio_de_noticias()
        assert len(p) == 1 and p[0]['critical'] and 'INTU' in p[0]['detail'] and 'BRO' not in p[0]['detail']

    def test_avisa_si_fallan_varias_busquedas_el_mismo_dia(self, tmp_path, monkeypatch):
        hoy = wd._now().date().isoformat()
        cache = {'A': {'veredicto': 'SIN_DATOS', 'fecha': hoy},
                 'B': {'veredicto': 'EVENTO', 'fecha': '2026-10-21', 'ultimo_fallo': hoy},
                 'C': {'veredicto': 'SIN_DATOS', 'fecha': hoy},
                 'D': {'veredicto': 'CICLICO', 'fecha': hoy}}
        self._docs(tmp_path, monkeypatch, [], cache)
        p = wd._estudio_de_noticias()
        assert len(p) == 1 and p[0]['status'] == 'busquedas_vacias' and '3 empresas' in p[0]['detail']

    def test_un_fallo_suelto_no_es_noticia(self, tmp_path, monkeypatch):
        hoy = wd._now().date().isoformat()
        self._docs(tmp_path, monkeypatch, [], {'A': {'veredicto': 'SIN_DATOS', 'fecha': hoy}})
        assert wd._estudio_de_noticias() == []
