from pcdeal.marketplaces.osta import OstaAdapter
from pcdeal.marketplaces.olx_pl import OlxPlAdapter
from pcdeal.marketplaces.skelbiu import SkelbiuAdapter
from pcdeal.marketplaces.ss_lv import SsLvAdapter
from pcdeal.marketplaces.vinted import VintedAdapter


def marketplace_adapters(config):
    settings = config.get("marketplaces", {})
    ss_settings = settings.get("ss.lv", {})
    adapters = [
        SkelbiuAdapter(),
        VintedAdapter(),
        SsLvAdapter(enabled=ss_settings.get("enabled", True)),
        OstaAdapter(),
        OlxPlAdapter(),
    ]
    return adapters
