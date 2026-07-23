"""Pocket Option OTC asset catalog.

Symbols are labelled with Pocket Option's `_otc` suffix as used in their feed.
Categorised so the operator dashboard can group them.
"""
from __future__ import annotations

from typing import List, Dict


FOREX_OTC = [
    "EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDUSD_otc", "USDCAD_otc",
    "NZDUSD_otc", "USDCHF_otc", "EURGBP_otc", "EURJPY_otc", "GBPJPY_otc",
    "AUDJPY_otc", "EURAUD_otc", "EURCAD_otc", "EURCHF_otc", "GBPAUD_otc",
    "GBPCAD_otc", "GBPCHF_otc", "CADJPY_otc", "CHFJPY_otc", "AUDCAD_otc",
    "AUDCHF_otc", "AUDNZD_otc", "CADCHF_otc", "NZDJPY_otc", "NZDCAD_otc",
    "NZDCHF_otc", "EURNZD_otc",
    # Exotics
    "USDBRL_otc", "USDINR_otc", "USDPKR_otc", "USDBDT_otc", "USDIDR_otc",
    "USDCLP_otc", "USDCOP_otc", "USDMXN_otc", "USDPHP_otc", "USDSGD_otc",
    "USDTRY_otc", "USDZAR_otc", "USDRUB_otc", "USDNGN_otc", "USDARS_otc",
    "USDVND_otc", "USDEGP_otc", "USDMYR_otc", "USDDZD_otc", "USDTHB_otc",
    "USDJOD_otc", "USDCNH_otc", "USDPHP_otc", "AEDCNY_otc", "BHDCNY_otc",
    "KESUSD_otc", "MADUSD_otc", "OMRCNY_otc", "QARCNY_otc", "SARCNY_otc",
    "SYPUSD_otc", "TNDUSD_otc", "UAHUSD_otc", "YERUSD_otc", "LBPUSD_otc",
    "IRRUSD_otc", "JODCNY_otc",
]

CRYPTO_OTC = [
    "BTCUSD_otc", "ETHUSD_otc", "LTCUSD_otc", "BCHUSD_otc", "XRPUSD_otc",
    "DASHUSD_otc", "ETCUSD_otc", "TRXUSD_otc", "DOGEUSD_otc", "LINKUSD_otc",
    "ADAUSD_otc", "DOTUSD_otc", "MATICUSD_otc", "SOLUSD_otc", "AVAXUSD_otc",
    "TONUSD_otc", "BNBUSD_otc", "SHIBUSD_otc", "PEPEUSD_otc", "USDT-TRC_otc",
]

COMMODITIES_OTC = [
    "XAUUSD_otc", "XAGUSD_otc", "XPTUSD_otc", "XPDUSD_otc",
    "UKBrent_otc", "USCrude_otc", "NatGas_otc",
]

STOCKS_OTC = [
    "#AAPL_otc", "#AMZN_otc", "#BA_otc", "#CSCO_otc", "#INTC_otc",
    "#MSFT_otc", "#FB_otc", "#NFLX_otc", "#NVDA_otc", "#TSLA_otc",
    "#KO_otc", "#MCD_otc", "#PFE_otc", "#JPM_otc", "#JNJ_otc",
    "#GS_otc", "#BABA_otc", "#BIDU_otc", "#TWITTER_otc", "#VISA_otc",
    "#AXP_otc", "#YAND_otc", "#XOM_otc", "#CITI_otc", "#FDX_otc",
    "#MS_otc", "#UNH_otc", "#XPEV_otc", "#PLTR_otc",
]

INDICES_OTC = [
    "AUS200_otc", "100GBP_otc", "SP500_otc", "US100_otc",
    "US30_otc", "D30EUR_otc", "F40EUR_otc", "E50EUR_otc",
    "JPN225_otc", "H33HKD_otc",
]


def build_catalog() -> List[Dict]:
    """Build a de-duplicated catalog with display metadata."""
    groups = [
        ("forex", FOREX_OTC),
        ("crypto", CRYPTO_OTC),
        ("commodity", COMMODITIES_OTC),
        ("stock", STOCKS_OTC),
        ("index", INDICES_OTC),
    ]
    seen = set()
    catalog: List[Dict] = []
    for category, symbols in groups:
        for sym in symbols:
            if sym in seen:
                continue
            seen.add(sym)
            catalog.append({
                "symbol": sym,
                "display": pretty_name(sym),
                "category": category,
            })
    return catalog


def pretty_name(symbol: str) -> str:
    s = symbol.replace("_otc", "").replace("#", "")
    if len(s) == 6 and s.isalpha():
        return f"{s[:3]}/{s[3:]} OTC"
    return f"{s} OTC"


CATALOG = build_catalog()
CATALOG_MAP = {a["symbol"]: a for a in CATALOG}
