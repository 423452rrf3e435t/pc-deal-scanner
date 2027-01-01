from pcdeal.marketplaces.base import DisabledAdapter


class VintedAdapter(DisabledAdapter):
    def __init__(self):
        super().__init__(
            "vinted.lt",
            "Lithuania",
            "Disabled: Vinted terms restrict unauthorized bots, scraping, and crawling; no public marketplace-search API is available.",
            "https://www.vinted.com/terms_and_conditions",
            status="terms_restrict_automation",
        )
