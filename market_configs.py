#!/usr/bin/env python3
"""
MARKET CONFIGURATIONS
Definiciones de mercados internacionales para expansión futura
"""

# USA Markets (actual)
SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
NASDAQ100_URL = "https://en.wikipedia.org/wiki/Nasdaq-100"

# Wikipedia bloquea desde servidores tanto el navegador fingido como la identidad
# por defecto de Python: el integrador recibía un 403 cada día y no leía el S&P 500
# (solo lo decía el log), y el 30-nov-2026 un 429 al escáner VCP puso el cálculo
# en rojo. Su norma pide un agente que diga qué programa es.
SP500_AGENTE = 'stock-analyzer-pipeline/1.0 (daily batch, one request per run) python-requests'
SP500_GUARDADA = 'data/sp500_constituents.json'
SP500_MAX_DIAS = 45     # la lista cambia unas 20 veces al año: mes y medio aún vale
SP500_MIN_FILAS = 450   # menos es que la tabla de Wikipedia ha cambiado de forma


def sp500_tickers(guardada: str = SP500_GUARDADA, hoy=None) -> list[str]:
    """Los tickers del S&P 500 con guion (BRK-B). De Wikipedia; si falla, la última
    lista buena guardada, diciendo de qué día es, si no pasa de SP500_MAX_DIAS. Si
    tampoco, [] y el que llama decide."""
    import json
    from datetime import date
    from io import StringIO
    from pathlib import Path

    import pandas as pd
    import requests

    hoy = hoy or date.today()
    ruta = Path(guardada)
    try:
        r = requests.get(SP500_URL, headers={'User-Agent': SP500_AGENTE}, timeout=20)
        r.raise_for_status()
        simbolos = pd.read_html(StringIO(r.text))[0]['Symbol']
        tickers = sorted({s.strip().replace('.', '-') for s in simbolos if isinstance(s, str) and s.strip()})
        if len(tickers) < SP500_MIN_FILAS:
            raise ValueError(f'solo {len(tickers)} filas: la tabla ha cambiado')
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps({'fecha': hoy.isoformat(), 'tickers': tickers}, indent=0))
        print(f'✅ S&P 500: {len(tickers)} tickers de Wikipedia')
        return tickers
    except Exception as e:
        print(f'⚠️  S&P 500 de Wikipedia: {e}')
    try:
        d = json.loads(ruta.read_text())
        dias = (hoy - date.fromisoformat(d['fecha'])).days
    except Exception:
        print('   y no hay lista guardada: hoy sin S&P 500')
        return []
    if dias > SP500_MAX_DIAS:
        print(f'   y la guardada es de hace {dias} días: no se usa')
        return []
    print(f'   uso la lista guardada del {d["fecha"]} ({len(d["tickers"])} tickers)')
    return d['tickers']

# ═══════════════════════════════════════════════════════════════
# EUROPEAN MARKETS
# ═══════════════════════════════════════════════════════════════

DAX40_SYMBOLS = [
    # Germany DAX 40 - Top 40 German companies (XETRA)
    "SAP.DE",       # SAP SE
    "SIE.DE",       # Siemens AG
    "AIR.DE",       # Airbus SE
    "ALV.DE",       # Allianz SE
    "BAS.DE",       # BASF SE
    "BAYN.DE",      # Bayer AG
    "BMW.DE",       # BMW AG
    "VOW3.DE",      # Volkswagen AG
    "DB1.DE",       # Deutsche Boerse AG
    "DBK.DE",       # Deutsche Bank AG
    "DTE.DE",       # Deutsche Telekom AG
    "EOAN.DE",      # E.ON SE
    "FRE.DE",       # Fresenius SE
    "HEI.DE",       # HeidelbergCement AG
    "HEN3.DE",      # Henkel AG
    "IFX.DE",       # Infineon Technologies AG
    "MRK.DE",       # Merck KGaA
    "MUV2.DE",      # Munich Re
    "RWE.DE",       # RWE AG
    "ENR.DE",       # Siemens Energy AG
    "ADS.DE",       # Adidas AG
    "BEI.DE",       # Beiersdorf AG
    "CON.DE",       # Continental AG
    "1COV.DE",      # Covestro AG
    "DTG.DE",       # Daimler Truck Holding AG
    "DHL.DE",       # DHL Group
    "FME.DE",       # Fresenius Medical Care AG
    "HNR1.DE",      # Hannover Re
    "LIN.DE",       # Linde plc
    "MTX.DE",       # MTU Aero Engines AG
    "P911.DE",      # Porsche AG
    "PAH3.DE",      # Porsche Automobil Holding SE
    "PUM.DE",       # Puma SE
    "QIA.DE",       # Qiagen NV
    "RHM.DE",       # Rheinmetall AG
    "SRT3.DE",      # Sartorius AG (preferred)
    "SHL.DE",       # Siemens Healthineers AG
    "SY1.DE",       # Symrise AG
    "VNA.DE",       # Vonovia SE
    "ZAL.DE",       # Zalando SE
]

FTSE100_SYMBOLS = [
    # UK FTSE 100 - Top 40 most liquid UK companies (LSE)
    "SHEL.L",       # Shell plc
    "AZN.L",        # AstraZeneca
    "HSBA.L",       # HSBC Holdings
    "BP.L",         # BP plc
    "ULVR.L",       # Unilever
    "DGE.L",        # Diageo
    "GSK.L",        # GlaxoSmithKline
    "RIO.L",        # Rio Tinto
    "VOD.L",        # Vodafone
    "NG.L",         # National Grid
    "LSEG.L",       # London Stock Exchange Group
    "REL.L",        # RELX plc
    "CPG.L",        # Compass Group
    "AAL.L",        # Anglo American
    "EXPN.L",       # Experian
    # CRH.L y AHT.L ya no existen: CRH (2023) y Ashtead (2026, hoy Sunbelt
    # Rentals, SUNB) se llevaron la cotización a Nueva York. Se analizan desde
    # curated_tickers.py con su símbolo vivo.
    "ABF.L",        # Associated British Foods
    "ANTO.L",       # Antofagasta
    "BATS.L",       # British American Tobacco
    "GLEN.L",       # Glencore
    "PRU.L",        # Prudential plc
    "SSE.L",        # SSE plc
    "SVT.L",        # Severn Trent
    "TSCO.L",       # Tesco
    "BA.L",         # BAE Systems
    "RR.L",         # Rolls-Royce
    "LLOY.L",       # Lloyds Banking Group
    "BARC.L",       # Barclays
    "NWG.L",        # NatWest Group
    "STAN.L",       # Standard Chartered
    "LAND.L",       # British Land
    "SGE.L",        # Sage Group
    "IMB.L",        # Imperial Brands
    "WPP.L",        # WPP plc
    "BT-A.L",       # BT Group
    "MNDI.L",       # Mondi
    "PSON.L",       # Pearson
    "INF.L",        # Informa
    "WTB.L",        # Whitbread
]

CAC40_SYMBOLS = [
    # France CAC 40 - Full 40 French companies (Euronext Paris)
    "MC.PA",        # LVMH
    "OR.PA",        # L'Oréal
    "SAN.PA",       # Sanofi
    "TTE.PA",       # TotalEnergies
    "AIR.PA",       # Airbus
    "BN.PA",        # Danone
    "SAF.PA",       # Safran
    "CS.PA",        # AXA
    "SU.PA",        # Schneider Electric
    "BNP.PA",       # BNP Paribas
    "AI.PA",        # Air Liquide
    "KER.PA",       # Kering
    "RI.PA",        # Pernod Ricard
    "DG.PA",        # Vinci
    "DSY.PA",       # Dassault Systemes
    "EL.PA",        # EssilorLuxottica
    "HO.PA",        # Thales
    "SGO.PA",       # Saint-Gobain
    "VIV.PA",       # Vivendi
    "GLE.PA",       # Societe Generale
    "CA.PA",        # Carrefour
    "CAP.PA",       # Capgemini
    "EN.PA",        # Bouygues
    "VIE.PA",       # Veolia Environnement
    "ACA.PA",       # Credit Agricole
    "ML.PA",        # Michelin
    "RNO.PA",       # Renault
    "PUB.PA",       # Publicis Groupe
    "ORA.PA",       # Orange
    "LR.PA",        # Legrand
    "URW.PA",       # Unibail-Rodamco-Westfield
    "ENGI.PA",      # Engie
    "ERF.PA",       # Eurofins Scientific
    "RMS.PA",       # Hermes International
    "TEP.PA",       # Teleperformance
    "ALO.PA",       # Alstom
    "ATO.PA",       # Atos
    "WLN.PA",       # Worldline
    "STMPA.PA",     # STMicroelectronics NV (era STM.PA: Yahoo dejó de resolverlo)
]

IBEX35_SYMBOLS = [
    # Spain IBEX 35 - Top 35 Spanish companies (BME)
    "SAN.MC",       # Banco Santander
    "BBVA.MC",      # BBVA
    "IBE.MC",       # Iberdrola
    "ITX.MC",       # Inditex (Zara)
    "TEF.MC",       # Telefonica
    "REP.MC",       # Repsol
    "FER.MC",       # Ferrovial
    "AMS.MC",       # Amadeus IT
    "CABK.MC",      # CaixaBank
    "ENG.MC",       # Enagas
    "ACS.MC",       # ACS Actividades
    "NTGY.MC",      # Naturgy Energy
    "MAP.MC",       # Mapfre
    "IAG.MC",       # IAG (Iberia/BA parent)
    "GRF.MC",       # Grifols
    "RED.MC",       # Redeia Corporacion SA (ex Red Electrica)
    "MRL.MC",       # Merlin Properties
    "CLNX.MC",      # Cellnex Telecom
    "FDR.MC",       # Fluidra
    "SAB.MC",       # Banco Sabadell
]

AEX25_SYMBOLS = [
    # Netherlands AEX 25 - Top 25 Dutch companies (Euronext Amsterdam)
    "ASML.AS",      # ASML Holding
    "UNA.AS",       # Unilever (Amsterdam listing)
    "INGA.AS",      # ING Group
    "PHIA.AS",      # Philips
    "AD.AS",        # Ahold Delhaize
    "HEIA.AS",      # Heineken
    "WKL.AS",       # Wolters Kluwer
    "RAND.AS",      # Randstad NV
    "AKZA.AS",      # Akzo Nobel
    "ASRNL.AS",     # ASR Nederland NV
    "NN.AS",        # NN Group
    "AGN.AS",       # Aegon
    "KPN.AS",       # KPN
    "DSFIR.AS",     # DSM-Firmenich AG (era DSM.AS: Yahoo dejó de resolverlo)
    "MT.AS",        # ArcelorMittal SA (estaba en el CAC como MT.PA: Yahoo dejó de resolverlo)
    "ASM.AS",       # ASM International NV
    "PRX.AS",       # Prosus
    "IMCD.AS",      # IMCD
    "ABN.AS",       # ABN AMRO
    "BESI.AS",      # BE Semiconductor
    "LIGHT.AS",     # Signify
]

SMI20_SYMBOLS = [
    # Switzerland SMI 20 - Top 20 Swiss companies (SIX)
    "NESN.SW",      # Nestle
    "NOVN.SW",      # Novartis
    "ROP.SW",       # Roche (era ROG.SW: Yahoo dejó de resolverlo, 404 limpio)
    "UBSG.SW",      # UBS Group
    "BAER.SW",      # Julius Baer Group AG
    "ZURN.SW",      # Zurich Insurance
    "ABBN.SW",      # ABB
    "SREN.SW",      # Swiss Re
    "GIVN.SW",      # Givaudan
    "LONN.SW",      # Lonza Group
    "SIKA.SW",      # Sika AG
    "GEBN.SW",      # Geberit
    "SCMN.SW",      # Swisscom
    "SLHN.SW",      # Swiss Life
    "PGHN.SW",      # Partners Group
    "SGSN.SW",      # SGS SA
    "HOLN.SW",      # Holcim
    "SCHP.SW",      # Schindler
    "LOGN.SW",      # Logitech
    "ALC.SW",       # Alcon
]

FTSEMIB_SYMBOLS = [
    # Italy FTSE MIB - Top 20 Italian companies (Borsa Italiana)
    "ISP.MI",       # Intesa Sanpaolo
    "UCG.MI",       # UniCredit
    "ENI.MI",       # Eni
    "ENEL.MI",      # Enel
    # STMicroelectronics: se analiza en París (STMPA.PA); la de Milán es la
    # misma empresa y salía repetida
    "G.MI",         # Assicurazioni Generali
    "RACE.MI",      # Ferrari
    "TIT.MI",       # Telecom Italia
    "LDO.MI",       # Leonardo
    "BMED.MI",      # Banca Mediolanum
    "FBK.MI",       # FinecoBank
    "PST.MI",       # Poste Italiane
    "CPR.MI",       # Campari
    "TEN.MI",       # Tenaris
    "PRY.MI",       # Prysmian
    "MONC.MI",      # Moncler
    "STLAM.MI",     # Stellantis (Milan listing)
    "BAMI.MI",      # Banco BPM
    "A2A.MI",       # A2A
    "SRG.MI",       # Snam
]

# Asian Markets (futuro)
NIKKEI225_SYMBOLS = [
    # Japan Nikkei 225 - Top Japanese companies
    "7203.T",       # Toyota Motor Corp
    "6758.T",       # Sony Group Corp
    "6861.T",       # Keyence Corp
    "9984.T",       # SoftBank Group Corp
    "8306.T",       # Mitsubishi UFJ Financial
    "6902.T",       # Denso Corp
    "9432.T",       # NTT (Nippon Telegraph)
    "6501.T",       # Hitachi Ltd
    "6954.T",       # Fanuc Corp
    "7974.T",       # Nintendo Co Ltd
]


def get_all_european_symbols():
    """Retorna todos los simbolos europeos combinados (sin duplicados)"""
    all_symbols = (
        DAX40_SYMBOLS +
        FTSE100_SYMBOLS +
        CAC40_SYMBOLS +
        IBEX35_SYMBOLS +
        AEX25_SYMBOLS +
        SMI20_SYMBOLS +
        FTSEMIB_SYMBOLS
    )
    # Remove duplicates
    seen = set()
    unique = []
    for s in all_symbols:
        if s not in seen:
            seen.add(s)
            unique.append(s)
    return unique


def get_european_market_for_ticker(ticker: str) -> str:
    """Retorna el mercado europeo al que pertenece un ticker"""
    suffix_map = {
        '.DE': 'DAX40',
        '.L': 'FTSE100',
        '.PA': 'CAC40',
        '.MC': 'IBEX35',
        '.AS': 'AEX25',
        '.SW': 'SMI20',
        '.MI': 'FTSEMIB',
        '.CO': 'OMXCPH',   # Nasdaq Copenhagen (Dinamarca)
        '.ST': 'OMXSTO',   # Nasdaq Stockholm (Suecia)
        '.HE': 'OMXHEL',   # Nasdaq Helsinki (Finlandia)
        '.OL': 'OSEBX',    # Oslo Børs (Noruega)
        '.HK': 'HKEX',     # Hong Kong Stock Exchange
        '.SS': 'SSE',       # Shanghai Stock Exchange
    }
    for suffix, market in suffix_map.items():
        if ticker.endswith(suffix):
            return market
    return 'OTHER'


# Market Metadata
MARKETS = {
    "USA": {
        "sp500": {
            "name": "S&P 500",
            "size": 500,
            "currency": "USD",
            "timezone": "America/New_York",
            "exchange": "NYSE/NASDAQ",
            "source": SP500_URL,
            "active": True,
        },
        "nasdaq100": {
            "name": "NASDAQ 100",
            "size": 100,
            "currency": "USD",
            "timezone": "America/New_York",
            "exchange": "NASDAQ",
            "source": NASDAQ100_URL,
            "active": False,
        },
    },
    "Germany": {
        "dax40": {
            "name": "DAX 40",
            "size": 40,
            "currency": "EUR",
            "timezone": "Europe/Berlin",
            "exchange": "XETRA",
            "symbols": DAX40_SYMBOLS,
            "active": True,
        },
    },
    "UK": {
        "ftse100": {
            "name": "FTSE 100",
            "size": 100,
            "currency": "GBP",
            "timezone": "Europe/London",
            "exchange": "LSE",
            "symbols": FTSE100_SYMBOLS,
            "active": True,
        },
    },
    "France": {
        "cac40": {
            "name": "CAC 40",
            "size": 40,
            "currency": "EUR",
            "timezone": "Europe/Paris",
            "exchange": "Euronext Paris",
            "symbols": CAC40_SYMBOLS,
            "active": True,
        },
    },
    "Spain": {
        "ibex35": {
            "name": "IBEX 35",
            "size": 35,
            "currency": "EUR",
            "timezone": "Europe/Madrid",
            "exchange": "BME",
            "symbols": IBEX35_SYMBOLS,
            "active": True,
        },
    },
    "Netherlands": {
        "aex25": {
            "name": "AEX 25",
            "size": 25,
            "currency": "EUR",
            "timezone": "Europe/Amsterdam",
            "exchange": "Euronext Amsterdam",
            "symbols": AEX25_SYMBOLS,
            "active": True,
        },
    },
    "Switzerland": {
        "smi20": {
            "name": "SMI 20",
            "size": 20,
            "currency": "CHF",
            "timezone": "Europe/Zurich",
            "exchange": "SIX",
            "symbols": SMI20_SYMBOLS,
            "active": True,
        },
    },
    "Italy": {
        "ftsemib": {
            "name": "FTSE MIB",
            "size": 40,
            "currency": "EUR",
            "timezone": "Europe/Rome",
            "exchange": "Borsa Italiana",
            "symbols": FTSEMIB_SYMBOLS,
            "active": True,
        },
    },
    "Japan": {
        "nikkei225": {
            "name": "Nikkei 225",
            "size": 225,
            "currency": "JPY",
            "timezone": "Asia/Tokyo",
            "exchange": "TSE",
            "symbols": NIKKEI225_SYMBOLS[:10],
            "active": False,
        },
    },
}


def get_active_markets():
    """Retorna solo mercados activos"""
    active = {}
    for region, markets in MARKETS.items():
        for market_id, config in markets.items():
            if config.get("active", False):
                active[f"{region}_{market_id}"] = config
    return active


def get_market_symbols(market_id: str):
    """
    Obtiene símbolos de un mercado específico

    Args:
        market_id: ID del mercado (ej: "Germany_dax40", "USA_sp500")
    """
    region, market = market_id.split("_")

    if region not in MARKETS or market not in MARKETS[region]:
        raise ValueError(f"Mercado no encontrado: {market_id}")

    config = MARKETS[region][market]

    # Si tiene lista de símbolos directa
    if "symbols" in config:
        return config["symbols"]

    # Si tiene URL para scraping (como S&P 500)
    if "source" in config and region == "USA" and market == "sp500":
        import pandas as pd
        df = pd.read_html(config["source"])[0]
        return df['Symbol'].tolist()

    raise ValueError(f"No se pueden obtener símbolos para {market_id}")


if __name__ == "__main__":
    # Test
    print("MERCADOS CONFIGURADOS:")
    print("=" * 60)

    for region, markets in MARKETS.items():
        print(f"\n{region}:")
        for market_id, config in markets.items():
            status = "ACTIVO" if config.get("active") else "FUTURO"
            print(f"  {status} {config['name']} ({config['size']} stocks)")
            print(f"           Exchange: {config['exchange']} | Currency: {config['currency']}")

    print("\n\nMERCADOS ACTIVOS:")
    print("=" * 60)
    active = get_active_markets()
    for market_id, config in active.items():
        print(f"  {market_id}: {config['name']}")

    print(f"\nTotal European symbols: {len(get_all_european_symbols())}")
