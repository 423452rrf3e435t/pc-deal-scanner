from pcdeal.marketplaces.base import DisabledAdapter


class SkelbiuAdapter(DisabledAdapter):
    def __init__(self):
        super().__init__(
            "skelbiu.lt",
            "Lithuania",
            "Disabled: published terms prohibit automated bots, scraping, indexing, and text/data mining without authorization.",
            "https://www.skelbiu.lt/taisykles.html",
            status="terms_restrict_automation",
        )
